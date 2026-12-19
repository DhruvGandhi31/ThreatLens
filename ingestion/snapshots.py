"""The raw-snapshot contract between the ingest and normalise functions.

The ingest function stores each snapshot unchanged in S3 and queues a `SnapshotMessage`. The
message names the object key only; the bucket always comes from configuration, never from a message.
"""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from ingestion.adapters.base import SourceName

KEY_PATTERN = r"^raw/(urlhaus|threatfox)/\d{4}/\d{2}/\d{2}/[a-z]+-\d{8}T\d{6}Z\.json$"


class SnapshotMessage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: Literal[1] = 1
    source: SourceName
    key: Annotated[str, Field(pattern=KEY_PATTERN, max_length=256)]
    retrieved_at: AwareDatetime
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    synthetic: bool


def snapshot_key(source: SourceName, run_time: datetime) -> str:
    """One key per source per scheduled run, so a retried run overwrites rather than duplicates."""
    run = run_time.astimezone(UTC)
    return f"raw/{source}/{run:%Y/%m/%d}/{source}-{run:%Y%m%dT%H%M%SZ}.json"
