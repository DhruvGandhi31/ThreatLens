from datetime import UTC, datetime, timedelta

import pytest
from botocore.exceptions import ClientError

from ingestion.adapters.base import IndicatorType, SourceRecord
from pipeline.deduplicate import (
    Evidence,
    EvidenceStore,
    build_evidence,
    evidence_id,
    indicator_id,
)
from pipeline.normalise import NormalisedIndicator, normalise
from tests.fakes import FakeTable

OBSERVED = datetime(2026, 12, 19, 8, 15, 2, tzinfo=UTC)
DAY_1 = datetime(2026, 12, 20, 6, 0, tzinfo=UTC)
DAY_2 = DAY_1 + timedelta(days=1)


def record(
    raw: str = "hxxp://Dl.Payload-Host[.]example/bins/a.sh",
    *,
    source: str = "urlhaus",
    record_id: str = "100",
    content: str = "a" * 64,
    retrieved: datetime = DAY_1,
    kind: IndicatorType = IndicatorType.URL,
) -> SourceRecord:
    return SourceRecord(
        source=source,
        source_record_id=record_id,
        indicator_type=kind,
        raw_value=raw,
        observed_at=OBSERVED,
        retrieved_at=retrieved,
        content_hash=content,
        tags=("elf",),
    )


def evidence(rec: SourceRecord, key: str = "raw/urlhaus/day1.json") -> Evidence:
    return build_evidence(rec, normalise(rec.indicator_type, rec.raw_value), key, synthetic=True)


def test_indicator_id_depends_only_on_the_normalised_indicator() -> None:
    defanged = normalise(IndicatorType.URL, "hxxp://Dl.Payload-Host[.]example:80/bins/a.sh")
    plain = normalise(IndicatorType.URL, "http://dl.payload-host.example/bins/a.sh")
    other = normalise(IndicatorType.URL, "http://dl.payload-host.example/bins/b.sh")
    assert indicator_id(defanged) == indicator_id(plain)
    assert indicator_id(plain) != indicator_id(other)
    assert indicator_id(plain).startswith("ind_")
    assert len(indicator_id(plain)) == len("ind_") + 24


def test_indicator_id_separates_types_with_the_same_text() -> None:
    as_domain = NormalisedIndicator(type=IndicatorType.DOMAIN, value="payload-host.example")
    as_url = NormalisedIndicator(type=IndicatorType.URL, value="payload-host.example")
    assert indicator_id(as_domain) != indicator_id(as_url)


def test_evidence_id_is_stable_across_retrievals_and_changes_with_content() -> None:
    first = record()
    assert evidence_id(first) == evidence_id(record(retrieved=DAY_2))
    assert evidence_id(first) != evidence_id(record(content="b" * 64))
    assert evidence_id(first) != evidence_id(record(record_id="101"))
    assert evidence_id(first) != evidence_id(record(source="threatfox"))


def test_first_write_is_new_and_stores_provenance() -> None:
    table = FakeTable()
    ev = evidence(record())
    assert EvidenceStore(table).write(ev) is True

    items = table.partition(ev.indicator_id)
    assert set(items) == {"META", f"EV#{ev.evidence_id}"}
    assert items["META"]["indicator_value"] == "http://dl.payload-host.example/bins/a.sh"
    assert items["META"]["host"] == "dl.payload-host.example"
    assert items["META"]["sources"] == {"urlhaus"}
    stored = items[f"EV#{ev.evidence_id}"]
    assert stored["raw_value"] == "hxxp://Dl.Payload-Host[.]example/bins/a.sh"
    assert stored["observed_at"] == "2026-12-19T08:15:02.000000Z"
    assert (
        stored["first_retrieved_at"]
        == stored["last_retrieved_at"]
        == ("2026-12-20T06:00:00.000000Z")
    )
    assert stored["first_snapshot_key"] == stored["last_snapshot_key"] == "raw/urlhaus/day1.json"
    assert stored["content_hash"] == "a" * 64
    assert stored["synthetic"] is True
    assert stored["tags"] == ["elf"]
    assert "port" not in stored  # absent values are not stored as nulls


def test_writing_the_same_evidence_again_changes_nothing() -> None:
    table, ev = FakeTable(), evidence(record())
    store = EvidenceStore(table)
    store.write(ev)
    before = {key: dict(item) for key, item in table.items.items()}
    assert store.write(ev) is False
    assert table.items == before


def test_a_later_retrieval_moves_only_last_seen() -> None:
    table = FakeTable()
    store = EvidenceStore(table)
    first = evidence(record())
    later = evidence(record(retrieved=DAY_2), key="raw/urlhaus/day2.json")
    store.write(first)
    assert store.write(later) is False

    stored = table.partition(first.indicator_id)[f"EV#{first.evidence_id}"]
    assert stored["first_snapshot_key"] == "raw/urlhaus/day1.json"
    assert stored["last_snapshot_key"] == "raw/urlhaus/day2.json"
    assert stored["last_retrieved_at"] == "2026-12-21T06:00:00.000000Z"


def test_an_older_retrieval_processed_late_moves_only_first_seen() -> None:
    table = FakeTable()
    store = EvidenceStore(table)
    later = evidence(record(retrieved=DAY_2), key="raw/urlhaus/day2.json")
    store.write(later)
    assert store.write(evidence(record())) is False  # out of order, but not new

    stored = table.partition(later.indicator_id)[f"EV#{later.evidence_id}"]
    assert stored["first_snapshot_key"] == "raw/urlhaus/day1.json"
    assert stored["first_retrieved_at"] == "2026-12-20T06:00:00.000000Z"
    assert stored["last_snapshot_key"] == "raw/urlhaus/day2.json"


def test_the_same_indicator_from_two_sources_is_one_indicator_with_two_evidence() -> None:
    table = FakeTable()
    store = EvidenceStore(table)
    from_urlhaus = evidence(record())
    from_threatfox = evidence(
        record("http://dl.payload-host.example/bins/a.sh", source="threatfox", content="c" * 64),
        key="raw/threatfox/day1.json",
    )
    assert store.write(from_urlhaus) is True
    assert store.write(from_threatfox) is True

    assert from_urlhaus.indicator_id == from_threatfox.indicator_id
    items = table.partition(from_urlhaus.indicator_id)
    assert items["META"]["sources"] == {"urlhaus", "threatfox"}
    assert sum(sk.startswith("EV#") for sk in items) == 2


def test_other_dynamodb_errors_are_not_swallowed() -> None:
    table = FakeTable()
    table.fail_with = "ProvisionedThroughputExceededException"
    with pytest.raises(ClientError):
        EvidenceStore(table).write(evidence(record()))
