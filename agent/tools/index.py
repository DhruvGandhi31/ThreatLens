"""Read side of the evidence index, behind the agent's lookup tools.

`DynamoIndex` reads the table the normalise function writes; `MemoryIndex` holds evidence built from
the frozen fixtures, for tests, evals and local runs. Both are read-only.
"""

import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Protocol, Self, cast

from pydantic import AwareDatetime, BaseModel, ConfigDict, model_validator

from ingestion.adapters import ADAPTERS
from ingestion.fixtures import FIXTURE_DIR, load_manifest, load_snapshot
from pipeline.deduplicate import Evidence, build_evidence
from pipeline.deduplicate.store import timestamp
from pipeline.normalise import NormalisationError, normalise


class Window(BaseModel):
    """An investigation window, [start, end). Its job ID is stable, so a rerun is the same job."""

    model_config = ConfigDict(frozen=True)

    start: AwareDatetime
    end: AwareDatetime

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.end <= self.start:
            raise ValueError("window end must be after its start")
        return self

    @classmethod
    def day(cls, day: date) -> Self:
        start = datetime.combine(day, time(), tzinfo=UTC)
        return cls(start=start, end=start + timedelta(days=1))

    @classmethod
    def from_job_id(cls, job_id: str) -> Self:
        """The window a job ID names; the inverse of `job_id`."""
        match = _JOB_ID.fullmatch(job_id)
        if match is None:
            raise ValueError("not a job ID")
        start, end = (_parse_compact(part) for part in match.groups())
        return cls(start=start, end=end)

    def contains(self, moment: datetime) -> bool:
        return self.start <= moment < self.end

    @property
    def job_id(self) -> str:
        return f"job-{_compact(self.start)}-{_compact(self.end)}"


_COMPACT = "%Y%m%dT%H%M%SZ"
_JOB_ID = re.compile(r"job-(\d{8}T\d{6}Z)-(\d{8}T\d{6}Z)")


def _compact(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(_COMPACT)


def _parse_compact(text: str) -> datetime:
    return datetime.strptime(text, _COMPACT).replace(tzinfo=UTC)


class EvidenceIndex(Protocol):
    def indicator_ids(self, window: Window) -> list[str]: ...

    def observations(self, indicator_id: str, window: Window) -> list[Evidence]: ...


class MemoryIndex:
    def __init__(self, evidence: Iterable[Evidence]) -> None:
        self._evidence = tuple(evidence)

    def indicator_ids(self, window: Window) -> list[str]:
        return sorted({e.indicator_id for e in self._evidence if window.contains(e.retrieved_at)})

    def observations(self, indicator_id: str, window: Window) -> list[Evidence]:
        found = [
            e
            for e in self._evidence
            if e.indicator_id == indicator_id and window.contains(e.retrieved_at)
        ]
        return sorted(found, key=lambda e: e.evidence_id)


def fixture_evidence(directory: Path = FIXTURE_DIR) -> list[Evidence]:
    """The frozen fixtures through the same adapters and normalisation as the pipeline."""
    evidence = []
    for entry in load_manifest(directory).fixtures:
        result = ADAPTERS[entry.source].parse(load_snapshot(entry, directory))
        for record in result.records:
            try:
                indicator = normalise(record.indicator_type, record.raw_value)
            except NormalisationError:
                continue
            evidence.append(
                build_evidence(record, indicator, f"fixtures/{entry.file}", entry.synthetic)
            )
    return evidence


class ReadTable(Protocol):
    """The subset of a boto3 DynamoDB `Table` resource used here."""

    def scan(self, **kwargs: object) -> Mapping[str, object]: ...

    def query(self, **kwargs: object) -> Mapping[str, object]: ...


# Evidence seen in the window: first retrieved before its end and last retrieved after its start.
_IN_WINDOW = "#first < :end AND #last >= :start"
_NAMES = {"#pk": "pk", "#sk": "sk", "#first": "first_retrieved_at", "#last": "last_retrieved_at"}
_REQUIRED = (
    "evidence_id",
    "indicator_id",
    "indicator_type",
    "indicator_value",
    "source",
    "source_record_id",
    "content_hash",
    "raw_value",
    "observed_at",
    "synthetic",
)
_OPTIONAL = ("host", "port", "threat_type", "malware", "status", "confidence", "reporter")


class DynamoIndex:
    def __init__(self, table: ReadTable) -> None:
        self._table = table

    def indicator_ids(self, window: Window) -> list[str]:
        items = _pages(
            self._table.scan,
            FilterExpression=f"begins_with(#sk, :ev) AND {_IN_WINDOW}",
            ProjectionExpression="#pk",
            ExpressionAttributeNames=_NAMES,
            ExpressionAttributeValues={":ev": "EV#", **_window_values(window)},
        )
        return sorted({str(item["pk"]) for item in items})

    def observations(self, indicator_id: str, window: Window) -> list[Evidence]:
        items = _pages(
            self._table.query,
            KeyConditionExpression="#pk = :pk AND begins_with(#sk, :ev)",
            FilterExpression=_IN_WINDOW,
            ExpressionAttributeNames=_NAMES,
            ExpressionAttributeValues={":pk": indicator_id, ":ev": "EV#", **_window_values(window)},
        )
        return sorted((_evidence(item) for item in items), key=lambda e: e.evidence_id)


def _window_values(window: Window) -> dict[str, object]:
    return {":start": timestamp(window.start), ":end": timestamp(window.end)}


def _pages(
    operation: Callable[..., Mapping[str, object]], **request: object
) -> Iterator[Mapping[str, object]]:
    while True:
        response = operation(**request)
        yield from cast(list[Mapping[str, object]], response.get("Items", []))
        last = response.get("LastEvaluatedKey")
        if not last:
            return
        request["ExclusiveStartKey"] = last


def _evidence(item: Mapping[str, object]) -> Evidence:
    fields = {name: item[name] for name in _REQUIRED}
    fields |= {name: item.get(name) for name in _OPTIONAL}
    fields["retrieved_at"] = item["last_retrieved_at"]
    fields["snapshot_key"] = item["last_snapshot_key"]
    fields["tags"] = tuple(cast(list[str], item.get("tags", [])))
    return Evidence.model_validate(fields)
