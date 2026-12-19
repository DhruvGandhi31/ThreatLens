"""ThreatFox adapter for the `get_iocs` response (POST https://threatfox-api.abuse.ch/api/v1/).

Field names follow the ThreatFox API documentation. The hash `ioc_type` names below are
unverified: the documentation's type list was truncated when read on 2026-12-20. Check them
against the live `types` query before enabling live ingestion. Unknown types are rejected.
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from ingestion.adapters.base import (
    MAX_TEXT,
    FeedTimestamp,
    IndicatorType,
    ParseResult,
    RecordRejected,
    Snapshot,
    SourceName,
    SourceRecord,
    content_hash,
    load_entries,
    parse_entries,
)

IOC_TYPES: dict[str, IndicatorType] = {
    "url": IndicatorType.URL,
    "domain": IndicatorType.DOMAIN,
    "ip:port": IndicatorType.IP,
    "md5_hash": IndicatorType.MD5,
    "sha1_hash": IndicatorType.SHA1,
    "sha256_hash": IndicatorType.SHA256,
}

ShortText = Annotated[str, Field(max_length=256)]
Tag = Annotated[str, Field(max_length=256)]


class ThreatfoxEntry(BaseModel):
    model_config = ConfigDict(extra="ignore", coerce_numbers_to_str=True)

    id: Annotated[str, Field(min_length=1, max_length=64)]
    ioc: Annotated[str, Field(min_length=1, max_length=MAX_TEXT)]
    ioc_type: ShortText
    first_seen: FeedTimestamp
    threat_type: ShortText | None = None
    malware_printable: ShortText | None = None
    confidence_level: Annotated[int, Field(ge=0, le=100)] | None = None
    reporter: ShortText | None = None
    tags: Annotated[list[Tag], Field(max_length=64)] | None = None


def _to_record(entry: dict[str, object], snapshot: Snapshot) -> SourceRecord:
    item = ThreatfoxEntry.model_validate(entry)
    indicator_type = IOC_TYPES.get(item.ioc_type)
    if indicator_type is None:
        raise RecordRejected("unsupported_ioc_type")
    return SourceRecord(
        source="threatfox",
        source_record_id=item.id,
        indicator_type=indicator_type,
        raw_value=item.ioc,
        observed_at=item.first_seen,
        retrieved_at=snapshot.retrieved_at,
        content_hash=content_hash(entry),
        threat_type=item.threat_type,
        malware=item.malware_printable,
        confidence=item.confidence_level,
        reporter=item.reporter,
        tags=tuple(item.tags or ()),
    )


class ThreatfoxAdapter:
    source: SourceName = "threatfox"

    def parse(self, snapshot: Snapshot) -> ParseResult:
        entries = load_entries(snapshot, self.source, "data")
        return parse_entries(snapshot, entries, _to_record)
