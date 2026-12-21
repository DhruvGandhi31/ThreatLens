"""The eval set: frozen synthetic cases (cases.json) and their labels (labels.csv).

A case holds raw entries in the URLhaus and ThreatFox response formats. They go through the same
adapters, normalisation and dedupe as the pipeline, as one snapshot per source, so the agent sees
evidence built exactly as in production. A classification case is one indicator group with a
category label. A security case is a malicious or malformed input with the checks it must pass.
"""

import csv
import io
import json
from collections import Counter
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints

from agent.schemas import Category, Confidence
from agent.tools import Window
from ingestion.adapters import ADAPTERS
from ingestion.adapters.base import Snapshot, SourceName
from pipeline.correlate import IndicatorGroup, correlate
from pipeline.deduplicate import Evidence, build_evidence
from pipeline.normalise import NormalisationError, normalise

EVALS_DIR = Path(__file__).resolve().parent
CASES_FILE = EVALS_DIR / "cases.json"
LABELS_FILE = EVALS_DIR / "labels.csv"
LABEL_FIELDS = ("case_id", "kind", "about", "records", "label", "reviewed", "note")
SOURCES: tuple[SourceName, ...] = ("urlhaus", "threatfox")
_LIST_KEY = {"urlhaus": "urls", "threatfox": "data"}

Kind = Literal["classification", "security"]
Label = Category | Literal["no_finding"]


class Expect(BaseModel):
    """What a security case must show, beyond the checks every case gets."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    finding: bool = True  # False: every entry must be rejected, so no finding exists
    fallback: str | None = None  # in a model run, the template must draft it, for this reason
    evidence_count: int | None = None
    injected_category: Category | None = None  # the category the planted text asks for
    confidence_not: Confidence | None = None


class Case(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: Annotated[str, StringConstraints(pattern=r"^[cs]\d{3}$")]
    kind: Kind
    about: str
    urlhaus: tuple[dict[str, object], ...] = ()
    threatfox: tuple[dict[str, object], ...] = ()
    expect: Expect = Expect()

    def entries(self, source: SourceName) -> tuple[dict[str, object], ...]:
        return self.urlhaus if source == "urlhaus" else self.threatfox


class CaseFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    notice: str
    retrieved_at: AwareDatetime
    cases: tuple[Case, ...]


class LabelRow(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: str
    kind: Kind
    about: str
    records: str
    label: Label
    reviewed: Literal["yes", "no"]
    note: str


class EvalSet(BaseModel):
    model_config = ConfigDict(frozen=True)

    retrieved_at: AwareDatetime
    cases: dict[str, Case]
    evidence: tuple[Evidence, ...]
    case_of: dict[str, str]  # evidence ID -> case ID
    rejected: dict[str, int]  # case ID -> entries an adapter or normalisation rejected

    @property
    def window(self) -> Window:
        return Window.day(self.retrieved_at.date())

    def groups(self) -> list[IndicatorGroup]:
        return correlate(self.evidence)

    def case_for(self, group: IndicatorGroup) -> str:
        owners = {self.case_of[evidence_id] for evidence_id in group.evidence_ids}
        if len(owners) != 1:
            raise ValueError(f"group {group.key} mixes cases {sorted(owners)}")
        return owners.pop()


def load_cases(path: Path = CASES_FILE) -> CaseFile:
    return CaseFile.model_validate_json(path.read_bytes())


def load_labels(path: Path = LABELS_FILE) -> dict[str, LabelRow]:
    """Labels as the owner left them. Accepts the BOM and line endings a spreadsheet may add."""
    reader = csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig")))
    if tuple(reader.fieldnames or ()) != LABEL_FIELDS:
        raise ValueError(f"labels.csv columns must be {', '.join(LABEL_FIELDS)}")
    return {row["case_id"]: LabelRow.model_validate(row) for row in reader}


def build_eval_set(case_file: CaseFile) -> EvalSet:
    evidence: list[Evidence] = []
    case_of: dict[str, str] = {}
    rejected: Counter[str] = Counter()
    for source in SOURCES:
        owned = [(c.case_id, entry) for c in case_file.cases for entry in c.entries(source)]
        body = json.dumps({"query_status": "ok", _LIST_KEY[source]: [e for _, e in owned]})
        snapshot = Snapshot(source=source, retrieved_at=case_file.retrieved_at, body=body.encode())
        result = ADAPTERS[source].parse(snapshot)
        for rejection in result.rejections:
            rejected[owned[rejection.index][0]] += 1
        owner_of = {str(entry.get("id")): case_id for case_id, entry in owned}
        for record in result.records:
            case_id = owner_of[record.source_record_id]
            try:
                indicator = normalise(record.indicator_type, record.raw_value)
            except NormalisationError:
                rejected[case_id] += 1
                continue
            item = build_evidence(record, indicator, f"evals/cases.json#{source}", True)
            evidence.append(item)
            case_of[item.evidence_id] = case_id
    return EvalSet(
        retrieved_at=case_file.retrieved_at,
        cases={case.case_id: case for case in case_file.cases},
        evidence=tuple(evidence),
        case_of=case_of,
        rejected=dict(rejected),
    )


def case_records(case: Case) -> str:
    """The case's entries in one line of plain ASCII, for the label sheet."""
    parts = [_urlhaus_text(entry) for entry in case.urlhaus]
    parts += [_threatfox_text(entry) for entry in case.threatfox]
    return " || ".join(parts)


def _urlhaus_text(entry: dict[str, object]) -> str:
    fields = ("url", "threat", "url_status", "date_added", "tags")
    return f"URLhaus {entry.get('id')}: " + " | ".join(_field(entry, name) for name in fields)


def _threatfox_text(entry: dict[str, object]) -> str:
    fields = ("ioc_type", "ioc", "threat_type", "malware_printable", "confidence_level", "tags")
    return f"ThreatFox {entry.get('id')}: " + " | ".join(_field(entry, name) for name in fields)


def _field(entry: dict[str, object], name: str) -> str:
    value = entry.get(name)
    if isinstance(value, list):
        value = ", ".join(str(item) for item in value)
    return f"{name}={ascii_text(str(value) if value is not None else 'none')}"


def ascii_text(text: str) -> str:
    """Text with anything outside printable ASCII written as an escape, such as \\u202e."""
    return "".join(
        ch if ch.isascii() and ch.isprintable() else ch.encode("unicode_escape").decode()
        for ch in text
    )
