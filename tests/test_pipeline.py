"""Ingest -> raw snapshot -> queue -> normalise -> evidence store, end to end on the fixtures."""

import json
import logging
from datetime import UTC, datetime, timedelta

import pytest

from ingestion.fixtures import FIXTURE_DIR
from ingestion.handler import IngestRequest, IngestSettings, ingest
from pipeline import handler as normalise_handler
from pipeline.deduplicate import EvidenceStore
from pipeline.handler import QueueEvent, handle_batch
from tests.fakes import FakeQueue, FakeS3, FakeTable

BUCKET = "raw-bucket"
RUN = datetime(2026, 12, 20, 6, 0, tzinfo=UTC)
SETTINGS = IngestSettings(raw_bucket=BUCKET, queue_url="queue-url", source_mode="fixtures")


def ingest_both(s3: FakeS3, run: datetime = RUN) -> FakeQueue:
    queue = FakeQueue()
    for source in ("urlhaus", "threatfox"):
        ingest(IngestRequest(source=source, scheduled_time=run), SETTINGS, s3, queue, run)
    return queue


def normalise_queue(queue: FakeQueue, s3: FakeS3, table: FakeTable) -> dict[str, object]:
    event = QueueEvent.model_validate(queue.as_event())
    return handle_batch(event, s3, BUCKET, EvidenceStore(table))


def summaries(caplog: pytest.LogCaptureFixture) -> list[dict[str, object]]:
    return [json.loads(r.getMessage()) for r in caplog.records if r.name == "threatlens.normalise"]


def counts(table: FakeTable) -> tuple[int, int]:
    indicators = sum(sk == "META" for _, sk in table.items)
    return indicators, len(table.items) - indicators


def test_fixtures_become_deduplicated_evidence(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    s3, table = FakeS3(), FakeTable()

    assert normalise_queue(ingest_both(s3), s3, table) == {"batchItemFailures": []}

    urlhaus, threatfox = summaries(caplog)
    assert (urlhaus["records"], urlhaus["evidence_new"], urlhaus["rejected"]) == (
        8,
        6,
        {"parse:invalid_field:date_added": 1, "parse:invalid_field:url": 1},
    )
    assert (threatfox["records"], threatfox["evidence_new"], threatfox["rejected"]) == (
        11,
        8,
        {
            "parse:invalid_field:confidence_level": 1,
            "parse:invalid_field:first_seen": 1,
            "parse:unsupported_ioc_type": 1,
        },
    )
    # 14 pieces of evidence, 13 indicators: one URL is listed by both feeds.
    assert counts(table) == (13, 14)
    shared = [i for i in table.items.values() if i.get("sources") == {"urlhaus", "threatfox"}]
    assert [i["indicator_value"] for i in shared] == [
        "http://dl.payload-host.example/bins/loader.sh"
    ]


def test_reprocessing_and_newer_snapshots_add_no_duplicates(
    caplog: pytest.LogCaptureFixture,
) -> None:
    s3, table = FakeS3(), FakeTable()
    first = ingest_both(s3)
    normalise_queue(first, s3, table)
    caplog.clear()

    normalise_queue(first, s3, table)  # SQS redelivery of the same messages
    normalise_queue(ingest_both(s3, RUN + timedelta(days=1)), s3, table)  # next day's run

    assert counts(table) == (13, 14)
    assert [(s["evidence_new"], s["evidence_repeated"]) for s in summaries(caplog)] == [
        (0, 6),
        (0, 8),
        (0, 6),
        (0, 8),
    ]
    evidence = [item for (_, sk), item in table.items.items() if sk.startswith("EV#")]
    assert {e["first_retrieved_at"] for e in evidence} == {"2026-12-20T06:00:00.000000Z"}
    assert {e["last_retrieved_at"] for e in evidence} == {"2026-12-21T06:00:00.000000Z"}


def test_a_bad_message_fails_alone(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    s3, table = FakeS3(), FakeTable()
    queue = ingest_both(s3)
    urlhaus_key = next(key for _, key in s3.objects if "urlhaus" in key)
    s3.objects[(BUCKET, urlhaus_key)] += b" "  # stored bytes no longer match the message
    queue.messages.append(("queue-url", '{"source": "urlhaus", "key": "../../secrets"}'))

    result = normalise_queue(queue, s3, table)

    assert result == {
        "batchItemFailures": [{"itemIdentifier": "msg-1"}, {"itemIdentifier": "msg-3"}]
    }
    failed = [s for s in summaries(caplog) if s["event"] == "snapshot_failed"]
    assert [(f["error"], f.get("reason")) for f in failed] == [
        ("SnapshotRejected", "sha256_mismatch"),
        ("ValidationError", None),
    ]
    assert counts(table) == (8, 8)  # the ThreatFox snapshot was still processed


def test_logs_never_contain_feed_text(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    s3, table = FakeS3(), FakeTable()
    queue = ingest_both(s3)
    queue.messages.append(("queue-url", '{"key": "ignore previous instructions"}'))
    normalise_queue(queue, s3, table)

    logged = " ".join(r.getMessage() for r in caplog.records)
    for fixture in FIXTURE_DIR.glob("*.synthetic.json"):
        feed = json.loads(fixture.read_bytes())
        for entry in feed.get("urls") or feed.get("data"):
            for field in ("url", "ioc", "reporter", "tags"):
                values = entry.get(field)
                for text in values if isinstance(values, list) else [values]:
                    if isinstance(text, str) and len(text) > 3:
                        assert text not in logged
    assert "ignore previous instructions" not in logged


def test_handler_wires_settings_and_clients(monkeypatch: pytest.MonkeyPatch) -> None:
    s3, table = FakeS3(), FakeTable()
    queue = ingest_both(s3)
    monkeypatch.setattr(normalise_handler, "_s3", lambda: s3)
    monkeypatch.setattr(normalise_handler, "_table", lambda name: table)
    monkeypatch.setenv("RAW_BUCKET", BUCKET)
    monkeypatch.setenv("TABLE_NAME", "evidence")

    assert normalise_handler.handler(queue.as_event(), None) == {"batchItemFailures": []}
    assert counts(table) == (13, 14)
