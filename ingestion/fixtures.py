"""Frozen fixtures as snapshots. A file whose bytes no longer match the manifest is refused."""

import hashlib
from pathlib import Path

from pydantic import AwareDatetime, BaseModel, ConfigDict

from ingestion.adapters.base import Snapshot, SourceName

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "datasets" / "fixtures"


class FixtureEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    file: str
    source: SourceName
    retrieved_at: AwareDatetime
    synthetic: bool
    endpoint: str
    format_reference: str
    sha256: str


class FixtureManifest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    notice: str
    fixtures: tuple[FixtureEntry, ...]


def load_manifest(directory: Path = FIXTURE_DIR) -> FixtureManifest:
    return FixtureManifest.model_validate_json((directory / "manifest.json").read_bytes())


def load_snapshot(entry: FixtureEntry, directory: Path = FIXTURE_DIR) -> Snapshot:
    if Path(entry.file).name != entry.file:
        raise ValueError("fixture file must be a bare file name")
    body = (directory / entry.file).read_bytes()
    if hashlib.sha256(body).hexdigest() != entry.sha256:
        raise ValueError(f"fixture {entry.file} does not match its pinned sha256")
    return Snapshot(source=entry.source, retrieved_at=entry.retrieved_at, body=body)


def fixture_entry(source: SourceName, directory: Path = FIXTURE_DIR) -> FixtureEntry:
    for entry in load_manifest(directory).fixtures:
        if entry.source == source:
            return entry
    raise LookupError(f"no fixture for {source}")
