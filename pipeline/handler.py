"""Normalise function: read a queued raw snapshot, normalise its records, store evidence.

Triggered by SQS, one snapshot per message. A failed message is reported back on its own, so only
it is retried; after the queue's receive limit it moves to the dead-letter queue. Logs carry
counts and fixed reason codes only, never feed text. Nothing here fetches or resolves an indicator.
"""

import hashlib
import json
import logging
import os
from collections import Counter
from collections.abc import Mapping
from functools import cache
from typing import Protocol, Self

import boto3
from botocore.exceptions import ClientError
from pydantic import BaseModel, ConfigDict, Field

from ingestion.adapters import ADAPTERS
from ingestion.adapters.base import Snapshot
from ingestion.snapshots import SnapshotMessage
from pipeline.deduplicate import EvidenceStore, build_evidence
from pipeline.deduplicate.store import Table
from pipeline.normalise import NormalisationError, normalise

LOG = logging.getLogger("threatlens.normalise")
LOG.setLevel(logging.INFO)

MAX_SNAPSHOT_BYTES = 16 * 1024 * 1024


class SnapshotRejected(ValueError):
    """The stored snapshot cannot be used. `reason` is a fixed code."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class ObjectReader(Protocol):
    def get_object(self, **kwargs: object) -> Mapping[str, object]: ...


class QueueRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    message_id: str = Field(alias="messageId")
    body: str


class QueueEvent(BaseModel):
    model_config = ConfigDict(extra="ignore")

    records: list[QueueRecord] = Field(alias="Records")


class NormaliseSettings(BaseModel):
    model_config = ConfigDict(frozen=True)

    raw_bucket: str
    table_name: str

    @classmethod
    def from_env(cls) -> Self:
        return cls(raw_bucket=os.environ["RAW_BUCKET"], table_name=os.environ["TABLE_NAME"])


def read_snapshot(s3: ObjectReader, bucket: str, message: SnapshotMessage) -> Snapshot:
    response = s3.get_object(Bucket=bucket, Key=message.key)
    size = response.get("ContentLength")
    if not isinstance(size, int) or size > MAX_SNAPSHOT_BYTES:
        raise SnapshotRejected("too_large")
    stream = response["Body"]  # botocore StreamingBody
    body = stream.read(MAX_SNAPSHOT_BYTES + 1)
    if len(body) > MAX_SNAPSHOT_BYTES:
        raise SnapshotRejected("too_large")
    if hashlib.sha256(body).hexdigest() != message.sha256:
        raise SnapshotRejected("sha256_mismatch")
    return Snapshot(source=message.source, retrieved_at=message.retrieved_at, body=body)


def process(
    message: SnapshotMessage, s3: ObjectReader, bucket: str, store: EvidenceStore
) -> dict[str, object]:
    """Store every usable record of one snapshot as evidence; count the rest by reason."""
    result = ADAPTERS[message.source].parse(read_snapshot(s3, bucket, message))
    rejected = Counter(f"parse:{r.reason}" for r in result.rejections)
    new = repeated = 0
    for record in result.records:
        try:
            indicator = normalise(record.indicator_type, record.raw_value)
        except NormalisationError as exc:
            rejected[f"normalise:{exc.reason}"] += 1
            continue
        if store.write(build_evidence(record, indicator, message.key, message.synthetic)):
            new += 1
        else:
            repeated += 1
    return {
        "event": "snapshot_normalised",
        "source": message.source,
        "key": message.key,
        "synthetic": message.synthetic,
        "records": len(result.records) + len(result.rejections),
        "evidence_new": new,
        "evidence_repeated": repeated,
        "rejected": dict(sorted(rejected.items())),
    }


def handle_batch(
    event: QueueEvent, s3: ObjectReader, bucket: str, store: EvidenceStore
) -> dict[str, list[dict[str, str]]]:
    failures = []
    for record in event.records:
        try:
            summary = process(SnapshotMessage.model_validate_json(record.body), s3, bucket, store)
        except Exception as exc:  # any failure: retry this message only, then dead-letter it
            LOG.error(json.dumps(_failure(record.message_id, exc)))
            failures.append({"itemIdentifier": record.message_id})
            continue
        LOG.info(json.dumps(summary))
    return {"batchItemFailures": failures}


def _failure(message_id: str, exc: Exception) -> dict[str, str]:
    """Error type and fixed codes only: exception text can quote untrusted input."""
    detail = {"event": "snapshot_failed", "message_id": message_id, "error": type(exc).__name__}
    if isinstance(exc, SnapshotRejected | NormalisationError):
        detail["reason"] = exc.reason
    elif isinstance(exc, ClientError):
        detail["reason"] = str(exc.response.get("Error", {}).get("Code", "unknown"))
    return detail


@cache
def _s3() -> ObjectReader:
    return boto3.client("s3")


@cache
def _table(name: str) -> Table:
    return boto3.resource("dynamodb").Table(name)


def handler(event: dict[str, object], context: object) -> dict[str, list[dict[str, str]]]:
    settings = NormaliseSettings.from_env()
    store = EvidenceStore(_table(settings.table_name))
    return handle_batch(QueueEvent.model_validate(event), _s3(), settings.raw_bucket, store)
