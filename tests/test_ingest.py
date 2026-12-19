import hashlib
import json
import re
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from ingestion import handler as ingest_handler
from ingestion.fixtures import fixture_entry, load_snapshot
from ingestion.handler import IngestRequest, IngestSettings, ingest
from ingestion.snapshots import SnapshotMessage, snapshot_key
from tests.fakes import FakeQueue, FakeS3

RUN = datetime(2026, 12, 20, 6, 0, tzinfo=UTC)
NOW = RUN + timedelta(seconds=3)
SETTINGS = IngestSettings(raw_bucket="raw-bucket", queue_url="queue-url", source_mode="fixtures")
SCHEDULE_TF = Path(__file__).resolve().parents[1] / "infra" / "terraform" / "schedule.tf"


def test_snapshot_key_is_per_source_and_run_in_utc() -> None:
    sydney = timezone(timedelta(hours=11))
    assert snapshot_key("urlhaus", RUN) == "raw/urlhaus/2026/12/20/urlhaus-20261220T060000Z.json"
    assert snapshot_key("threatfox", RUN.astimezone(sydney)) == (
        "raw/threatfox/2026/12/20/threatfox-20261220T060000Z.json"
    )


@pytest.mark.parametrize(
    "key",
    [
        "raw/urlhaus/../../etc/passwd",
        "raw/other/2026/12/20/other-20261220T060000Z.json",
        "/raw/urlhaus/2026/12/20/urlhaus-20261220T060000Z.json",
        "raw/urlhaus/2026/12/20/urlhaus-20261220T060000Z.json\n",
    ],
)
def test_message_refuses_keys_outside_the_raw_layout(key: str) -> None:
    with pytest.raises(ValidationError):
        SnapshotMessage(
            source="urlhaus", key=key, retrieved_at=NOW, sha256="0" * 64, synthetic=True
        )


def test_message_refuses_extra_fields_such_as_a_bucket() -> None:
    message = SnapshotMessage(
        source="urlhaus",
        key=snapshot_key("urlhaus", RUN),
        retrieved_at=NOW,
        sha256="0" * 64,
        synthetic=True,
    )
    tampered = {**json.loads(message.model_dump_json()), "bucket": "someone-elses-bucket"}
    with pytest.raises(ValidationError):
        SnapshotMessage.model_validate(tampered)


@pytest.mark.parametrize("source", ["urlhaus", "threatfox"])
def test_ingest_stores_the_fixture_unchanged_and_queues_it(source: str) -> None:
    s3, queue = FakeS3(), FakeQueue()
    message = ingest(IngestRequest(source=source, scheduled_time=RUN), SETTINGS, s3, queue, NOW)

    fixture = load_snapshot(fixture_entry(source)).body
    assert s3.objects == {("raw-bucket", message.key): fixture}
    assert s3.metadata[("raw-bucket", message.key)] == {
        "source": source,
        "retrieved-at": NOW.isoformat(),
        "sha256": hashlib.sha256(fixture).hexdigest(),
        "synthetic": "true",
    }
    assert queue.messages == [("queue-url", message.model_dump_json())]
    assert message.key == snapshot_key(source, RUN)
    assert message.sha256 == hashlib.sha256(fixture).hexdigest()
    assert message.retrieved_at == NOW
    assert message.synthetic is True


def test_a_retried_run_overwrites_its_snapshot_instead_of_adding_one() -> None:
    s3, queue = FakeS3(), FakeQueue()
    request = IngestRequest(source="urlhaus", scheduled_time=RUN)
    ingest(request, SETTINGS, s3, queue, NOW)
    ingest(request, SETTINGS, s3, queue, NOW + timedelta(minutes=1))
    assert len(s3.objects) == 1
    assert len({SnapshotMessage.model_validate_json(b).key for _, b in queue.messages}) == 1


def test_without_a_scheduled_time_the_key_uses_the_current_time() -> None:
    message = ingest(IngestRequest(source="urlhaus"), SETTINGS, FakeS3(), FakeQueue(), NOW)
    assert message.key == snapshot_key("urlhaus", NOW)


def test_request_refuses_unknown_sources_and_fields() -> None:
    with pytest.raises(ValidationError):
        IngestRequest.model_validate({"source": "pastebin"})
    with pytest.raises(ValidationError):
        IngestRequest.model_validate({"source": "urlhaus", "url": "http://feed.example/"})


def test_live_mode_does_not_exist_yet(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RAW_BUCKET", "raw-bucket")
    monkeypatch.setenv("QUEUE_URL", "queue-url")
    monkeypatch.setenv("SOURCE_MODE", "live")
    with pytest.raises(ValidationError):
        IngestSettings.from_env()


def test_handler_reads_the_scheduler_event(monkeypatch: pytest.MonkeyPatch) -> None:
    s3, queue = FakeS3(), FakeQueue()
    monkeypatch.setattr(ingest_handler, "_clients", lambda: (s3, queue))
    monkeypatch.setenv("RAW_BUCKET", "raw-bucket")
    monkeypatch.setenv("QUEUE_URL", "queue-url")
    monkeypatch.delenv("SOURCE_MODE", raising=False)

    result = ingest_handler.handler(
        {"source": "threatfox", "scheduled_time": "2026-12-20T06:00:00Z"}, None
    )

    assert result["event"] == "snapshot_queued"
    assert result["key"] == "raw/threatfox/2026/12/20/threatfox-20261220T060000Z.json"
    assert len(queue.messages) == 1


def test_the_schedule_input_keeps_the_scheduler_placeholder_literal() -> None:
    # Scheduler substitutes only the literal placeholder. Terraform's jsonencode escapes < and >,
    # which sent the placeholder text itself to the function on the first deploy.
    match = re.search(r'^\s*input\s*=\s*"(.*)"\s*$', SCHEDULE_TF.read_text(), re.MULTILINE)
    assert match is not None
    template = match.group(1).replace('\\"', '"')
    assert "<aws.scheduler.scheduled-time>" in template

    event = json.loads(
        template.replace("${each.key}", "urlhaus").replace(
            "<aws.scheduler.scheduled-time>", "2026-12-20T06:00:00Z"
        )
    )
    assert IngestRequest.model_validate(event).scheduled_time == RUN
