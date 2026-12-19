"""Dedupe keys and provenance records.

An indicator is identified by its normalised type and value, so the same indicator from any source
or snapshot gets the same `indicator_id`. Each feed record about it is one piece of evidence,
identified by source, source record ID and content hash. Reading the same record again in a later
snapshot gives the same `evidence_id`, so repeats and retries never create duplicates.
"""

import hashlib

from pydantic import AwareDatetime, BaseModel, ConfigDict

from ingestion.adapters.base import IndicatorType, SourceName, SourceRecord
from pipeline.normalise import NormalisedIndicator

ID_HEX_LENGTH = 24  # 96 bits of SHA-256


def indicator_id(indicator: NormalisedIndicator) -> str:
    return "ind_" + _digest(indicator.type, indicator.value)


def evidence_id(record: SourceRecord) -> str:
    return "ev_" + _digest(record.source, record.source_record_id, record.content_hash)


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:ID_HEX_LENGTH]


class Evidence(BaseModel):
    """One feed record about one indicator, with its provenance."""

    model_config = ConfigDict(frozen=True)

    evidence_id: str
    indicator_id: str
    indicator_type: IndicatorType
    indicator_value: str
    host: str | None
    port: int | None
    source: SourceName
    source_record_id: str
    content_hash: str
    raw_value: str
    observed_at: AwareDatetime
    retrieved_at: AwareDatetime
    snapshot_key: str
    synthetic: bool
    threat_type: str | None
    malware: str | None
    status: str | None
    confidence: int | None
    reporter: str | None
    tags: tuple[str, ...]


def build_evidence(
    record: SourceRecord,
    indicator: NormalisedIndicator,
    snapshot_key: str,
    synthetic: bool,
) -> Evidence:
    return Evidence(
        evidence_id=evidence_id(record),
        indicator_id=indicator_id(indicator),
        indicator_type=indicator.type,
        indicator_value=indicator.value,
        host=indicator.host,
        port=indicator.port,
        source=record.source,
        source_record_id=record.source_record_id,
        content_hash=record.content_hash,
        raw_value=record.raw_value,
        observed_at=record.observed_at,
        retrieved_at=record.retrieved_at,
        snapshot_key=snapshot_key,
        synthetic=synthetic,
        threat_type=record.threat_type,
        malware=record.malware,
        status=record.status,
        confidence=record.confidence,
        reporter=record.reporter,
        tags=record.tags,
    )
