"""Reviewer decisions, one file per finding next to it in the review queue.

A decision is written once: it cannot be changed or replaced, and the finding file itself is never
edited. A finding with no decision file is pending.
"""

from typing import Annotated, Literal

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, StringConstraints

from agent.graph.queue import ReviewQueue, write_once
from agent.schemas.finding import MAX_STATEMENT_LENGTH, FindingId, JobId, visible

Verdict = Literal["approved", "rejected"]
Status = Literal["pending", "approved", "rejected"]

Note = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=MAX_STATEMENT_LENGTH),
    AfterValidator(visible),
]

DECISION_SUFFIX = ".decision.json"


class Decision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    job_id: JobId
    finding_id: FindingId
    verdict: Verdict
    decided_at: AwareDatetime
    note: Note = ""


class DecisionStore:
    def __init__(self, queue: ReviewQueue) -> None:
        self._queue = queue

    def get(self, job_id: str, finding_id: str) -> Decision | None:
        path = self._queue.path(job_id, finding_id, DECISION_SUFFIX)
        if not path.is_file():
            return None
        return Decision.model_validate_json(path.read_bytes())

    def add(self, decision: Decision) -> bool:
        """Record a decision. Returns False, and changes nothing, if the finding has one."""
        path = self._queue.path(decision.job_id, decision.finding_id, DECISION_SUFFIX)
        return write_once(path, decision.model_dump_json(indent=2) + "\n")

    def status(self, job_id: str, finding_id: str) -> Status:
        decision = self.get(job_id, finding_id)
        return decision.verdict if decision else "pending"
