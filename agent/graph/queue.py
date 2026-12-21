"""Review queue: one JSON file per finding under <root>/<job_id>/.

A finding is written once and never replaced, so rerunning a job cannot overwrite a finding or undo
a review, and the graph skips groups whose finding is already queued instead of drafting them again.
"""

from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from agent.schemas import Finding
from agent.schemas.finding import FindingId, JobId

_JOB_ID = TypeAdapter(JobId)
_FINDING_ID = TypeAdapter(FindingId)


def _matches(adapter: TypeAdapter[str], name: str) -> bool:
    try:
        adapter.validate_python(name)
    except ValidationError:
        return False
    return True


def write_once(path: Path, text: str) -> bool:
    """Create the file with this text. Returns False, and changes nothing, if it already exists."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8", newline="\n") as file:
            file.write(text)
    except FileExistsError:
        return False
    return True


class ReviewQueue:
    def __init__(self, root: Path) -> None:
        self.root = root

    def path(self, job_id: str, finding_id: str, suffix: str = ".json") -> Path:
        # Both IDs must match fixed patterns, so neither can point outside the queue directory.
        job = _JOB_ID.validate_python(job_id)
        return self.root / job / f"{_FINDING_ID.validate_python(finding_id)}{suffix}"

    def contains(self, job_id: str, finding_id: str) -> bool:
        return self.path(job_id, finding_id).exists()

    def add(self, finding: Finding) -> bool:
        """Queue a finding. Returns False, and changes nothing, if it is already queued."""
        path = self.path(finding.job_id, finding.finding_id)
        return write_once(path, finding.model_dump_json(indent=2) + "\n")

    def get(self, job_id: str, finding_id: str) -> Finding | None:
        path = self.path(job_id, finding_id)
        if not path.is_file():
            return None
        return Finding.model_validate_json(path.read_bytes())

    def findings(self) -> list[Finding]:
        """Every queued finding, by job and then finding ID. Other files are ignored."""
        if not self.root.is_dir():
            return []
        jobs = sorted(p for p in self.root.iterdir() if p.is_dir() and _matches(_JOB_ID, p.name))
        return [
            Finding.model_validate_json(path.read_bytes())
            for job in jobs
            for path in sorted(job.glob("finding-*.json"))
            if _matches(_FINDING_ID, path.stem)
        ]
