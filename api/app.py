"""HTTP API behind the review screen.

It runs on the reviewer's machine, bound to 127.0.0.1, with no login, so it must not be exposed
further. Guards for the browser it serves:
- only loopback Host headers are accepted, which stops DNS rebinding;
- a request that changes anything must send JSON and, if it carries an Origin, a loopback one, so
  another site open in the same browser cannot approve or reject a finding;
- every response forbids framing, MIME sniffing and scripts or styles from anywhere else.
Approval needs every cited evidence ID to resolve in the evidence index for the finding's job.
"""

import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi import Path as PathParam
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict
from starlette.middleware.trustedhost import TrustedHostMiddleware

from agent.graph.queue import ReviewQueue
from agent.schemas import Category, Confidence, Finding
from agent.schemas.finding import FINDING_ID_PATTERN, JOB_ID_PATTERN
from agent.tools import Toolbox, Window
from api.decisions import Decision, DecisionStore, Note, Status, Verdict
from api.export import EvidenceById, Export, build_export, to_markdown
from pipeline.deduplicate import Evidence

LOOPBACK_HOSTS = ["127.0.0.1", "localhost"]
_LOOPBACK_ORIGIN = re.compile(r"http://(?:127\.0\.0\.1|localhost)(?::\d{1,5})?")
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; "
        "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}

JobIdParam = Annotated[str, PathParam(pattern=JOB_ID_PATTERN)]
FindingIdParam = Annotated[str, PathParam(pattern=FINDING_ID_PATTERN)]
Clock = Callable[[], datetime]


class FindingSummary(BaseModel):
    job_id: str
    finding_id: str
    indicator: str
    category: Category
    confidence: Confidence
    drafted_by: str
    fallback_reason: str | None
    status: Status


class FindingDetail(BaseModel):
    finding: Finding
    status: Status
    decision: Decision | None
    evidence: list[Evidence]  # the cited records that resolve, in citation order
    unresolved_evidence_ids: list[str]


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: Verdict
    note: Note = ""


def _utc_now() -> datetime:
    return datetime.now(UTC)


def window_evidence(toolbox: Toolbox, job_id: str) -> EvidenceById:
    """Every piece of evidence the index holds for the job's investigation window."""
    window = Window.from_job_id(job_id)
    return {
        item.evidence_id: item
        for indicator in toolbox.search_indicators(window)
        for item in toolbox.get_observations(indicator, window)
    }


def create_app(
    queue: ReviewQueue,
    toolbox: Toolbox,
    web_dir: Path | None = None,
    clock: Clock = _utc_now,
) -> FastAPI:
    app = FastAPI(title="ThreatLens review", docs_url=None, redoc_url=None, openapi_url=None)
    decisions = DecisionStore(queue)

    def found(job_id: str, finding_id: str) -> Finding:
        finding = queue.get(job_id, finding_id)
        if finding is None:
            raise HTTPException(404, "finding_not_found")
        return finding

    @app.get("/api/findings")
    def list_findings() -> list[FindingSummary]:
        return [
            FindingSummary(
                **finding.model_dump(include=set(FindingSummary.model_fields)),
                status=decisions.status(finding.job_id, finding.finding_id),
            )
            for finding in queue.findings()
        ]

    @app.get("/api/findings/{job_id}/{finding_id}")
    def get_finding(job_id: JobIdParam, finding_id: FindingIdParam) -> FindingDetail:
        finding = found(job_id, finding_id)
        by_id = window_evidence(toolbox, job_id)
        decision = decisions.get(job_id, finding_id)
        return FindingDetail(
            finding=finding,
            status=decision.verdict if decision else "pending",
            decision=decision,
            evidence=[by_id[i] for i in finding.evidence_ids if i in by_id],
            unresolved_evidence_ids=[i for i in finding.evidence_ids if i not in by_id],
        )

    @app.post("/api/findings/{job_id}/{finding_id}/decision", status_code=201)
    def decide(
        job_id: JobIdParam, finding_id: FindingIdParam, request: DecisionRequest
    ) -> Decision:
        finding = found(job_id, finding_id)
        if request.verdict == "approved":
            by_id = window_evidence(toolbox, job_id)
            if not all(i in by_id for i in finding.evidence_ids):
                raise HTTPException(409, "evidence_unresolved")
        decision = Decision(
            job_id=job_id,
            finding_id=finding_id,
            verdict=request.verdict,
            decided_at=clock(),
            note=request.note,
        )
        if not decisions.add(decision):
            raise HTTPException(409, "already_decided")
        return decision

    def export() -> Export:
        approved = []
        for finding in queue.findings():
            decision = decisions.get(finding.job_id, finding.finding_id)
            if decision and decision.verdict == "approved":
                approved.append((finding, decision))
        jobs: dict[str, EvidenceById] = {}

        def evidence_for_job(job_id: str) -> EvidenceById:
            if job_id not in jobs:
                jobs[job_id] = window_evidence(toolbox, job_id)
            return jobs[job_id]

        return build_export(approved, evidence_for_job, clock())

    @app.get("/api/export.json")
    def export_json() -> Response:
        text = export().model_dump_json(indent=2) + "\n"
        return _download(text, "application/json", "threatlens-findings.json")

    @app.get("/api/export.md")
    def export_markdown() -> Response:
        text = to_markdown(export())
        return _download(text, "text/markdown; charset=utf-8", "threatlens-findings.md")

    if web_dir is not None:
        app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOOPBACK_HOSTS)
    app.middleware("http")(_guard)  # added last, so it is outermost and sets headers on every reply
    return app


def _download(content: str, media_type: str, filename: str) -> Response:
    disposition = f'attachment; filename="{filename}"'
    return Response(content, media_type=media_type, headers={"Content-Disposition": disposition})


async def _guard(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    if request.method in _SAFE_METHODS:
        response = await call_next(request)
    elif not _loopback_origin(request.headers.get("origin")):
        response = JSONResponse({"detail": "origin_not_allowed"}, status_code=403)
    elif request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        response = JSONResponse({"detail": "json_required"}, status_code=415)
    else:
        response = await call_next(request)
    response.headers.update(SECURITY_HEADERS)
    return response


def _loopback_origin(origin: str | None) -> bool:
    """No Origin means no browser sent it (or a same-origin GET); one that is sent must be local."""
    return origin is None or _LOOPBACK_ORIGIN.fullmatch(origin) is not None
