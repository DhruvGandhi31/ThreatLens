"""Ingest function: snapshot one source, store it unchanged in S3, queue it for normalisation.

Live ingestion is off (owner decision, 2026-12-20). The only snapshot source is the bundled
synthetic fixture, so nothing here contacts abuse.ch or any listed indicator.
"""

import hashlib
import json
import logging
import os
from datetime import UTC, datetime
from functools import cache
from typing import Literal, Protocol, Self

import boto3
from pydantic import AwareDatetime, BaseModel, ConfigDict

from ingestion.adapters.base import SourceName
from ingestion.fixtures import fixture_entry, load_snapshot
from ingestion.snapshots import SnapshotMessage, snapshot_key

LOG = logging.getLogger("threatlens.ingest")
LOG.setLevel(logging.INFO)


class ObjectWriter(Protocol):
    def put_object(self, **kwargs: object) -> object: ...


class QueueSender(Protocol):
    def send_message(self, **kwargs: object) -> object: ...


class IngestRequest(BaseModel):
    """The scheduler's input: which source, and the scheduled time of this run."""

    model_config = ConfigDict(extra="forbid")

    source: SourceName
    scheduled_time: AwareDatetime | None = None


class IngestSettings(BaseModel):
    model_config = ConfigDict(frozen=True)

    raw_bucket: str
    queue_url: str
    source_mode: Literal["fixtures"]  # "live" does not exist yet; any other value fails loudly

    @classmethod
    def from_env(cls) -> Self:
        return cls(
            raw_bucket=os.environ["RAW_BUCKET"],
            queue_url=os.environ["QUEUE_URL"],
            source_mode=os.environ.get("SOURCE_MODE", "fixtures"),
        )


def ingest(
    request: IngestRequest,
    settings: IngestSettings,
    s3: ObjectWriter,
    sqs: QueueSender,
    now: datetime,
) -> SnapshotMessage:
    entry = fixture_entry(request.source)
    body = load_snapshot(entry).body
    key = snapshot_key(request.source, request.scheduled_time or now)
    digest = hashlib.sha256(body).hexdigest()
    s3.put_object(
        Bucket=settings.raw_bucket,
        Key=key,
        Body=body,
        ContentType="application/json",
        Metadata={
            "source": request.source,
            "retrieved-at": now.isoformat(),
            "sha256": digest,
            "synthetic": str(entry.synthetic).lower(),
        },
    )
    message = SnapshotMessage(
        source=request.source,
        key=key,
        retrieved_at=now,
        sha256=digest,
        synthetic=entry.synthetic,
    )
    sqs.send_message(QueueUrl=settings.queue_url, MessageBody=message.model_dump_json())
    return message


@cache
def _clients() -> tuple[ObjectWriter, QueueSender]:
    return boto3.client("s3"), boto3.client("sqs")


def handler(event: dict[str, object], context: object) -> dict[str, object]:
    s3, sqs = _clients()
    request = IngestRequest.model_validate(event)
    message = ingest(request, IngestSettings.from_env(), s3, sqs, datetime.now(UTC))
    summary = {"event": "snapshot_queued", **message.model_dump(mode="json")}
    LOG.info(json.dumps(summary))
    return summary
