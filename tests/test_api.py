"""Review API: listing, evidence side by side, write-once decisions, export, and the browser guards.

Findings come from the template report job over the frozen fixtures, as a reviewer would see them.
"""

import json
import re
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent.graph import Budget, BudgetLimits, ReviewQueue, run_job
from agent.schemas import Finding
from agent.tools import MemoryIndex, Toolbox, Window, fixture_evidence
from api.app import SECURITY_HEADERS, create_app
from api.decisions import DECISION_SUFFIX
from api.export import Export, ExportedFinding, fenced, to_markdown
from tests.agent_support import JOB_ID, make_evidence

pytestmark = pytest.mark.usefixtures("event_loop_sockets")

NOW = datetime(2026, 12, 22, 3, 0, tzinfo=UTC)
LOCAL = "http://127.0.0.1"


@pytest.fixture
def queue(tmp_path: Path) -> ReviewQueue:
    queue = ReviewQueue(tmp_path / "queue")
    index = MemoryIndex(fixture_evidence())
    run_job(Window.day(date(2026, 12, 20)), Toolbox(index), None, Budget(BudgetLimits()), queue)
    return queue


def make_client(queue: ReviewQueue, evidence: list | None = None, **kwargs: object) -> TestClient:
    index = MemoryIndex(fixture_evidence() if evidence is None else evidence)
    app = create_app(queue, Toolbox(index), clock=lambda: NOW, **kwargs)  # type: ignore[arg-type]
    return TestClient(app, base_url=LOCAL)


@pytest.fixture
def client(queue: ReviewQueue) -> TestClient:
    return make_client(queue)


def first(client: TestClient) -> dict:
    return client.get("/api/findings").json()[0]


def detail_url(summary: dict) -> str:
    return f"/api/findings/{summary['job_id']}/{summary['finding_id']}"


def decide(client: TestClient, summary: dict, verdict: str, note: str = "", **kwargs: object):
    return client.post(
        detail_url(summary) + "/decision", json={"verdict": verdict, "note": note}, **kwargs
    )


def test_lists_every_queued_finding_as_pending(client: TestClient) -> None:
    findings = client.get("/api/findings").json()
    assert len(findings) == 11
    assert {f["status"] for f in findings} == {"pending"}
    assert {f["drafted_by"] for f in findings} == {"baseline"}


def test_detail_shows_the_cited_evidence_in_order(client: TestClient) -> None:
    summary = first(client)
    detail = client.get(detail_url(summary)).json()
    cited = detail["finding"]["evidence_ids"]
    assert [e["evidence_id"] for e in detail["evidence"]] == cited
    assert detail["unresolved_evidence_ids"] == []
    assert detail["status"] == "pending"
    assert detail["decision"] is None


def test_a_decision_is_written_once_and_the_finding_is_never_edited(
    client: TestClient, queue: ReviewQueue
) -> None:
    summary = first(client)
    finding_file = queue.path(summary["job_id"], summary["finding_id"])
    before = finding_file.read_bytes()

    response = decide(client, summary, "approved", "checked against both records")
    assert response.status_code == 201
    assert response.json()["decided_at"] == "2026-12-22T03:00:00Z"
    again = decide(client, summary, "rejected")
    assert (again.status_code, again.json()["detail"]) == (409, "already_decided")

    assert finding_file.read_bytes() == before
    stored = json.loads(finding_file.with_suffix(DECISION_SUFFIX).read_text())
    assert stored["verdict"] == "approved"
    assert client.get(detail_url(summary)).json()["status"] == "approved"


def test_approval_needs_every_cited_evidence_id_to_resolve(queue: ReviewQueue) -> None:
    client = make_client(queue, evidence=[])
    summary = first(client)
    detail = client.get(detail_url(summary)).json()
    assert detail["evidence"] == []
    assert detail["unresolved_evidence_ids"] == list(detail["finding"]["evidence_ids"])

    response = decide(client, summary, "approved")
    assert (response.status_code, response.json()["detail"]) == (409, "evidence_unresolved")
    assert decide(client, summary, "rejected").status_code == 201  # rejecting needs no evidence


def test_unknown_or_malformed_ids_touch_nothing(client: TestClient, queue: ReviewQueue) -> None:
    summary = first(client)
    missing = {**summary, "finding_id": "finding-" + "0" * 24}
    assert client.get(detail_url(missing)).status_code == 404
    assert decide(client, missing, "approved").status_code == 404
    for bad in ("finding-..%2F..%2Fx", "FINDING-" + "0" * 24, "finding-" + "0" * 23 + "g"):
        response = client.get(f"/api/findings/{summary['job_id']}/{bad}")
        assert response.status_code in (404, 422)
        assert decide(client, {**summary, "finding_id": bad}, "approved").status_code in (404, 422)
    assert not list(queue.root.rglob("*" + DECISION_SUFFIX))


@pytest.mark.parametrize(
    "body",
    [
        {"verdict": "published"},
        {"verdict": "approved", "review_status": "approved"},
        {"verdict": "approved", "note": "hidden\u202etext"},
        {"verdict": "approved", "note": "x" * 501},
    ],
)
def test_decision_requests_are_validated(client: TestClient, body: dict) -> None:
    response = client.post(detail_url(first(client)) + "/decision", json=body)
    assert response.status_code == 422


def test_other_sites_in_the_browser_cannot_decide(client: TestClient, queue: ReviewQueue) -> None:
    summary = first(client)
    cross_site = decide(client, summary, "approved", headers={"Origin": "https://evil.example"})
    assert (cross_site.status_code, cross_site.json()["detail"]) == (403, "origin_not_allowed")
    form = client.post(
        detail_url(summary) + "/decision",
        content="verdict=approved",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert form.status_code == 415
    assert not list(queue.root.rglob("*" + DECISION_SUFFIX))

    local = decide(client, summary, "approved", headers={"Origin": "http://localhost:5173"})
    assert local.status_code == 201


def test_only_loopback_host_names_are_served(queue: ReviewQueue) -> None:
    rebound = TestClient(make_client(queue).app, base_url="http://attacker.example")
    assert rebound.get("/api/findings").status_code == 400


def test_every_response_carries_the_security_headers(client: TestClient) -> None:
    for response in (client.get("/api/findings"), client.get("/api/nothing-here")):
        for name, value in SECURITY_HEADERS.items():
            assert response.headers[name] == value


def test_export_holds_approved_findings_only_with_their_evidence(client: TestClient) -> None:
    approved, rejected = client.get("/api/findings").json()[:2]
    decide(client, approved, "approved", "ok")
    decide(client, rejected, "rejected")

    response = client.get("/api/export.json")
    assert response.headers["content-disposition"].startswith("attachment")
    export = Export.model_validate_json(response.content)
    assert [f.finding_id for f in export.findings] == [approved["finding_id"]]
    item = export.findings[0]
    assert item.review_status == "approved"
    assert item.review_note == "ok"
    assert [e.evidence_id for e in item.evidence] == list(item.evidence_ids)
    assert export.withheld == ()


def test_export_withholds_a_finding_whose_evidence_no_longer_resolves(queue: ReviewQueue) -> None:
    summary = first(make_client(queue))
    decide(make_client(queue), summary, "approved")
    unresolved = make_client(queue, evidence=[])
    export = Export.model_validate_json(unresolved.get("/api/export.json").content)
    assert export.findings == ()
    assert export.withheld == (summary["finding_id"],)
    markdown = unresolved.get("/api/export.md").text
    assert summary["finding_id"] in markdown.split("## Withheld")[1]


HOSTILE = [
    "Tag reads ``` then <img src=x onerror=alert(1)> and [click](http://evil.example/login)",
    "````text",
]


def hostile_export() -> Export:
    evidence = make_evidence(record_id="9\n```\n<b>x</b>")
    finding = ExportedFinding(
        finding_id="finding-" + "a" * 24,
        job_id=JOB_ID,
        indicator="http://a.example/<script>",
        category="malware_distribution",
        confidence="low",
        observed_facts=tuple(HOSTILE),
        inferences=(),
        limitations=("One source.",),
        evidence_ids=(evidence.evidence_id,),
        drafted_by="model",
        fallback_reason=None,
        reviewed_at=NOW,
        review_note="`",
        evidence=(evidence,),
    )
    return Export(exported_at=NOW, findings=(finding,), withheld=())


def outside_fences(markdown: str) -> str:
    """The Markdown with every fenced block removed, matching each fence to its own closer."""
    kept, fence = [], None
    for line in markdown.split("\n"):
        if fence is None and (opening := re.match(r"(`{3,})text$", line)):
            fence = opening[1]
        elif fence is not None and line == fence:
            fence = None
        elif fence is None:
            kept.append(line)
    assert fence is None, "unclosed fence"
    return "\n".join(kept)


def test_markdown_keeps_feed_and_model_text_inside_fences() -> None:
    markdown = to_markdown(hostile_export())
    outside = outside_fences(markdown)
    for text in ("<", "](", "http", "evil", "script", "onerror", "a.example"):
        assert text not in outside
    assert "<img src=x onerror=alert(1)>" in markdown  # kept, but only as text in a fence
    assert "\n<b>x</b>" not in markdown  # a newline in feed text cannot start a line


def test_a_fence_is_longer_than_any_backtick_run_inside() -> None:
    lines = ["a ``` b", "````", "`"]
    block = fenced(lines)
    assert block[0] == "`````text"
    assert block[-1] == "`````"
    assert fenced(["plain"])[0] == "```text"


def test_the_queue_lists_findings_and_ignores_other_files(queue: ReviewQueue) -> None:
    findings = queue.findings()
    job_dir = queue.root / findings[0].job_id
    (job_dir / "notes.json").write_text("{}")
    (job_dir / (findings[0].finding_id + DECISION_SUFFIX)).write_text("{}")
    (queue.root / "not-a-job").mkdir()
    assert [f.finding_id for f in queue.findings()] == [f.finding_id for f in findings]
    assert isinstance(queue.get(findings[0].job_id, findings[0].finding_id), Finding)
    assert queue.get(findings[0].job_id, "finding-" + "0" * 24) is None


def test_window_from_job_id_round_trips() -> None:
    window = Window.day(date(2026, 12, 20))
    assert Window.from_job_id(window.job_id) == window
    with pytest.raises(ValueError):
        Window.from_job_id("job-2026")


def test_serves_the_built_screen_with_the_same_headers(queue: ReviewQueue, tmp_path: Path) -> None:
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<!doctype html><title>ThreatLens</title>")
    client = make_client(queue, web_dir=web)
    response = client.get("/")
    assert "ThreatLens" in response.text
    csp = SECURITY_HEADERS["Content-Security-Policy"]
    assert response.headers["content-security-policy"] == csp
    assert client.get("/api/findings").status_code == 200
