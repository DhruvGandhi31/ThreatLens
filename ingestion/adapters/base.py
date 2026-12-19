"""Adapter contract: a raw feed snapshot goes in, typed source records come out.

Feed content is untrusted. Adapters only parse and validate it: they never fetch, resolve or
follow anything a record contains, and rejection reasons never echo feed values.
"""

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal, Protocol

from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, ValidationError

SourceName = Literal["urlhaus", "threatfox"]

MAX_TEXT = 4096  # longest raw indicator or feed text field accepted
FEED_TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S UTC"  # abuse.ch format, e.g. "2026-12-19 08:15:02 UTC"


class IndicatorType(StrEnum):
    URL = "url"
    DOMAIN = "domain"
    IP = "ip"
    MD5 = "md5"
    SHA1 = "sha1"
    SHA256 = "sha256"


class FeedError(ValueError):
    """The snapshot as a whole is unusable: not JSON, wrong envelope or an error status."""


class RecordRejected(ValueError):
    """One feed entry is unusable. `reason` is a fixed code, never feed text."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Snapshot(BaseModel):
    """Raw response body from one source, as retrieved."""

    model_config = ConfigDict(frozen=True)

    source: SourceName
    retrieved_at: AwareDatetime
    body: bytes


class SourceRecord(BaseModel):
    """One feed entry with its provenance. `raw_value` is untrusted and not yet normalised."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source: SourceName
    source_record_id: str
    indicator_type: IndicatorType
    raw_value: str
    observed_at: AwareDatetime
    retrieved_at: AwareDatetime
    content_hash: str
    threat_type: str | None = None
    malware: str | None = None
    status: str | None = None
    confidence: int | None = None
    reporter: str | None = None
    tags: tuple[str, ...] = ()


class Rejection(BaseModel):
    model_config = ConfigDict(frozen=True)

    source: SourceName
    index: int
    reason: str


class ParseResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    records: tuple[SourceRecord, ...]
    rejections: tuple[Rejection, ...]


class SourceAdapter(Protocol):
    source: SourceName

    def parse(self, snapshot: Snapshot) -> ParseResult: ...


def parse_feed_timestamp(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("timestamp must be a string")
    return datetime.strptime(value, FEED_TIMESTAMP_FORMAT).replace(tzinfo=UTC)


FeedTimestamp = Annotated[datetime, BeforeValidator(parse_feed_timestamp)]


def content_hash(entry: dict[str, object]) -> str:
    """SHA-256 of the entry as canonical JSON, so the same entry always hashes the same.

    Also rejects entries holding text that is not valid Unicode (JSON allows lone surrogates).
    """
    canonical = json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    try:
        data = canonical.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise RecordRejected("invalid_unicode") from exc
    return hashlib.sha256(data).hexdigest()


def load_entries(snapshot: Snapshot, source: SourceName, list_key: str) -> list[object]:
    """Check the abuse.ch envelope and return the entry list. `no_results` is an empty list."""
    if snapshot.source != source:
        raise FeedError(f"snapshot is not from {source}")
    try:
        payload = json.loads(snapshot.body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FeedError("body is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise FeedError("body is not a JSON object")
    status = payload.get("query_status")
    if status == "no_results":
        return []
    if status != "ok":
        raise FeedError("query_status is not 'ok'")
    entries = payload.get(list_key)
    if not isinstance(entries, list):
        raise FeedError(f"'{list_key}' is not a list")
    return entries


RecordBuilder = Callable[[dict[str, object], Snapshot], SourceRecord]


def parse_entries(snapshot: Snapshot, entries: list[object], build: RecordBuilder) -> ParseResult:
    """Build a record per entry. A bad entry becomes a rejection; it never stops the batch."""
    records: list[SourceRecord] = []
    rejections: list[Rejection] = []
    for index, entry in enumerate(entries):
        try:
            if not isinstance(entry, dict):
                raise RecordRejected("not_an_object")
            records.append(build(entry, snapshot))
        except (RecordRejected, ValidationError) as exc:
            reason = _rejection_reason(exc)
            rejections.append(Rejection(source=snapshot.source, index=index, reason=reason))
    return ParseResult(records=tuple(records), rejections=tuple(rejections))


def _rejection_reason(exc: RecordRejected | ValidationError) -> str:
    if isinstance(exc, RecordRejected):
        return exc.reason
    loc = exc.errors()[0]["loc"]  # field names from our schema, never feed text
    return f"invalid_field:{loc[0]}" if loc else "invalid_entry"
