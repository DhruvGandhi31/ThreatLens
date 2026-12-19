import hashlib
import ipaddress
import shutil
from pathlib import Path

import pytest

from ingestion.adapters import ADAPTERS, IndicatorType, SourceRecord
from ingestion.fixtures import FIXTURE_DIR, load_manifest, load_snapshot
from pipeline.normalise import NormalisedIndicator, normalise

RESERVED_SUFFIXES = (
    ".example",
    ".test",
    ".invalid",
    ".example.com",
    ".example.net",
    ".example.org",
)
RESERVED_NETWORKS = [
    ipaddress.ip_network(cidr)
    for cidr in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32")
]
SYNTHETIC_HASHES = {
    hashlib.new(name, label, usedforsecurity=False).hexdigest()
    for label in (b"threatlens-synthetic-payload-1", b"threatlens-synthetic-payload-2")
    for name in ("md5", "sha1", "sha256")
}


def fixture_records() -> list[SourceRecord]:
    records: list[SourceRecord] = []
    for entry in load_manifest().fixtures:
        records.extend(ADAPTERS[entry.source].parse(load_snapshot(entry)).records)
    return records


def is_reserved(indicator: NormalisedIndicator) -> bool:
    if indicator.type in (IndicatorType.MD5, IndicatorType.SHA1, IndicatorType.SHA256):
        return indicator.value in SYNTHETIC_HASHES
    host = indicator.host or indicator.value
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host.endswith(RESERVED_SUFFIXES)
    return any(address in network for network in RESERVED_NETWORKS)


def test_every_fixture_is_marked_synthetic() -> None:
    assert all(entry.synthetic for entry in load_manifest().fixtures)


def test_every_fixture_record_normalises_to_reserved_space() -> None:
    records = fixture_records()
    assert records
    for record in records:
        indicator = normalise(record.indicator_type, record.raw_value)
        assert is_reserved(indicator), record.source_record_id


def test_tampered_fixture_is_refused(tmp_path: Path) -> None:
    entry = load_manifest().fixtures[0]
    shutil.copy(FIXTURE_DIR / entry.file, tmp_path / entry.file)
    with (tmp_path / entry.file).open("ab") as handle:
        handle.write(b" ")
    with pytest.raises(ValueError, match="pinned sha256"):
        load_snapshot(entry, tmp_path)
