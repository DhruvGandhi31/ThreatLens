"""URLhaus adapter for the "recent URLs" response (GET https://urlhaus-api.abuse.ch/v1/urls/recent/).

Field names follow the URLhaus API documentation. Fields the pipeline does not use
(urlhaus_reference, host, blacklists, larted) are ignored; `host` in particular is not trusted,
the host is derived from `url` during normalisation.
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from ingestion.adapters.base import (
    MAX_TEXT,
    FeedTimestamp,
    IndicatorType,
    ParseResult,
    Snapshot,
    SourceName,
    SourceRecord,
    content_hash,
    load_entries,
    parse_entries,
)

ShortText = Annotated[str, Field(max_length=256)]
Tag = Annotated[str, Field(max_length=256)]


class UrlhausEntry(BaseModel):
    model_config = ConfigDict(extra="ignore", coerce_numbers_to_str=True)

    id: Annotated[str, Field(min_length=1, max_length=64)]
    url: Annotated[str, Field(min_length=1, max_length=MAX_TEXT)]
    date_added: FeedTimestamp
    url_status: ShortText | None = None
    threat: ShortText | None = None
    reporter: ShortText | None = None
    tags: Annotated[list[Tag], Field(max_length=64)] | None = None


def _to_record(entry: dict[str, object], snapshot: Snapshot) -> SourceRecord:
    item = UrlhausEntry.model_validate(entry)
    return SourceRecord(
        source="urlhaus",
        source_record_id=item.id,
        indicator_type=IndicatorType.URL,
        raw_value=item.url,
        observed_at=item.date_added,
        retrieved_at=snapshot.retrieved_at,
        content_hash=content_hash(entry),
        threat_type=item.threat,
        status=item.url_status,
        reporter=item.reporter,
        tags=tuple(item.tags or ()),
    )


class UrlhausAdapter:
    source: SourceName = "urlhaus"

    def parse(self, snapshot: Snapshot) -> ParseResult:
        entries = load_entries(snapshot, self.source, "urls")
        return parse_entries(snapshot, entries, _to_record)
