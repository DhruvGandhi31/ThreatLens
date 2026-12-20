"""Review queue: one JSON file per finding under <root>/<job_id>/.

A finding is written once and never replaced, so rerunning a job cannot overwrite a finding or undo
a review, and the graph skips groups whose finding is already queued instead of drafting them again.
"""

from pathlib import Path

from pydantic import TypeAdapter

from agent.schemas import Finding
from agent.schemas.finding import FindingId, JobId

_JOB_ID = TypeAdapter(JobId)
_FINDING_ID = TypeAdapter(FindingId)


class ReviewQueue:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _path(self, job_id: str, finding_id: str) -> Path:
        # Both IDs must match fixed patterns, so neither can point outside the queue directory.
        job = _JOB_ID.validate_python(job_id)
        return self.root / job / f"{_FINDING_ID.validate_python(finding_id)}.json"

    def contains(self, job_id: str, finding_id: str) -> bool:
        return self._path(job_id, finding_id).exists()

    def add(self, finding: Finding) -> bool:
        """Queue a finding. Returns False, and changes nothing, if it is already queued."""
        path = self._path(finding.job_id, finding.finding_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("x", encoding="utf-8", newline="\n") as file:
                file.write(finding.model_dump_json(indent=2) + "\n")
        except FileExistsError:
            return False
        return True
