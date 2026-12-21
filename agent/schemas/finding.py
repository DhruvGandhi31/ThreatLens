"""Finding contract.

The model fills in a `FindingDraft` through the `draft_finding` tool. The application adds the
finding and job IDs, the indicator and the review status, so no model output can set them. Every
finding starts as "pending": nothing here approves or publishes anything.
"""

import hashlib
import re
import unicodedata
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
)

Category = Literal[
    "malware_distribution",
    "command_and_control",
    "malware_sample",
    "suspected_phishing",
    "insufficient_evidence",
]
Confidence = Literal["low", "medium", "high"]

MAX_STATEMENTS = 10
MAX_STATEMENT_LENGTH = 500
MAX_CITED_EVIDENCE = 50
ID_HEX_LENGTH = 24

# Control, format (bidi overrides, zero-width) and surrogate characters can hide text from a
# reviewer.
_HIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Cs"})


def visible(text: str) -> str:
    if any(unicodedata.category(ch) in _HIDDEN_CATEGORIES for ch in text):
        raise ValueError("statement contains control or invisible characters")
    return text


# Models sometimes start a statement with a list marker ("- ", "+"). One is dropped; "**" is kept.
_LIST_MARKER = re.compile(r"[-+*](?![-+*])\s*")


def _without_list_marker(value: object) -> object:
    if not isinstance(value, str):
        return value
    text = value.strip()
    marker = _LIST_MARKER.match(text)
    return text[marker.end() :] if marker else text


Statement = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_STATEMENT_LENGTH),
    BeforeValidator(_without_list_marker),
    AfterValidator(visible),
]
JOB_ID_PATTERN = r"^job-\d{8}T\d{6}Z-\d{8}T\d{6}Z$"
FINDING_ID_PATTERN = rf"^finding-[0-9a-f]{{{ID_HEX_LENGTH}}}$"

EvidenceId = Annotated[str, StringConstraints(pattern=rf"^ev_[0-9a-f]{{{ID_HEX_LENGTH}}}$")]
JobId = Annotated[str, StringConstraints(pattern=JOB_ID_PATTERN)]
FindingId = Annotated[str, StringConstraints(pattern=FINDING_ID_PATTERN)]


class FindingDraft(BaseModel):
    """What the model may write: the `draft_finding` tool input."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    category: Category
    confidence: Confidence
    observed_facts: Annotated[tuple[Statement, ...], Field(min_length=1, max_length=MAX_STATEMENTS)]
    inferences: Annotated[tuple[Statement, ...], Field(max_length=MAX_STATEMENTS)]
    evidence_ids: Annotated[
        tuple[EvidenceId, ...], Field(min_length=1, max_length=MAX_CITED_EVIDENCE)
    ]
    limitations: Annotated[tuple[Statement, ...], Field(min_length=1, max_length=MAX_STATEMENTS)]


class Finding(BaseModel):
    """A finding in the review queue."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    finding_id: FindingId
    job_id: JobId
    indicator: str
    category: Category
    confidence: Confidence
    observed_facts: tuple[str, ...]
    inferences: tuple[str, ...]
    evidence_ids: tuple[EvidenceId, ...]
    limitations: tuple[str, ...]
    review_status: Literal["pending"] = "pending"
    drafted_by: Literal["model", "baseline"]
    fallback_reason: str | None = None  # why the baseline replaced a model draft


def finding_id(job_id: str, group_key: str) -> str:
    """Stable per job and group, so a rerun of the same job finds the finding it already queued."""
    digest = hashlib.sha256(f"{job_id}\x1f{group_key}".encode()).hexdigest()
    return "finding-" + digest[:ID_HEX_LENGTH]
