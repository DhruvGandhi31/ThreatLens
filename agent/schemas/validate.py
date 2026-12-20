"""Schema and evidence validation for model drafts.

A draft passes only if it matches the schema exactly (no extra fields) and every evidence ID it
cites is unique and belongs to the evidence retrieved for that group in this run. A cited ID shows
that the record exists, not that it supports the claim: human review checks that.
"""

from collections.abc import Set

from pydantic import ValidationError

from agent.schemas.finding import FindingDraft


class DraftRejected(ValueError):
    """The draft is unusable. `reason` is a fixed code, never model text."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def validate_draft(arguments: object, retrieved_evidence: Set[str]) -> FindingDraft:
    try:
        draft = FindingDraft.model_validate(arguments)
    except ValidationError:
        raise DraftRejected("schema") from None
    cited = set(draft.evidence_ids)
    if len(cited) != len(draft.evidence_ids):
        raise DraftRejected("duplicate_evidence")
    if not cited <= retrieved_evidence:
        raise DraftRejected("unknown_evidence")
    return draft
