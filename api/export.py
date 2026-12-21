"""Export of approved findings, as JSON or Markdown.

Only approved findings are exported, each with the provenance of the evidence it cites. One whose
evidence no longer resolves is withheld and listed by ID instead. In Markdown, every value that came
from a feed, a model or the reviewer sits inside a fenced text block, so no renderer can turn it
into a link, an image or HTML.
"""

import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict

from agent.schemas import Category, Confidence, Finding
from api.decisions import Decision
from pipeline.deduplicate import Evidence

EvidenceById = Mapping[str, Evidence]


class ExportedFinding(BaseModel):
    model_config = ConfigDict(frozen=True)

    finding_id: str
    job_id: str
    indicator: str
    category: Category
    confidence: Confidence
    observed_facts: tuple[str, ...]
    inferences: tuple[str, ...]
    limitations: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    drafted_by: str
    fallback_reason: str | None
    review_status: Literal["approved"] = "approved"
    reviewed_at: AwareDatetime
    review_note: str
    evidence: tuple[Evidence, ...]


class Export(BaseModel):
    model_config = ConfigDict(frozen=True)

    exported_at: AwareDatetime
    findings: tuple[ExportedFinding, ...]
    withheld: tuple[str, ...]  # approved, but cited evidence no longer resolves


def build_export(
    approved: Iterable[tuple[Finding, Decision]],
    evidence_for_job: Callable[[str], EvidenceById],
    now: datetime,
) -> Export:
    exported, withheld = [], []
    for finding, decision in approved:
        by_id = evidence_for_job(finding.job_id)
        if not all(evidence_id in by_id for evidence_id in finding.evidence_ids):
            withheld.append(finding.finding_id)
            continue
        exported.append(
            ExportedFinding(
                **finding.model_dump(exclude={"review_status"}),
                reviewed_at=decision.decided_at,
                review_note=decision.note,
                evidence=tuple(by_id[evidence_id] for evidence_id in finding.evidence_ids),
            )
        )
    return Export(exported_at=now, findings=tuple(exported), withheld=tuple(withheld))


def to_markdown(export: Export) -> str:
    count = len(export.findings)
    lines = [
        "# ThreatLens approved findings",
        "",
        f"Exported {_time(export.exported_at)}: {count} approved finding{'s' * (count != 1)}.",
        "A person approved each one. A feed listing is not proof that a host, file or person is",
        "malicious. Feed, model and reviewer text is shown in text blocks, so nothing in it is a",
        "live link.",
        "",
    ]
    for item in export.findings:
        lines += [f"## {item.finding_id}", "", *fenced(_body(item)), ""]
    if export.withheld:
        lines += ["## Withheld", "", "Approved, but cited evidence no longer resolves:", ""]
        lines += [f"- {finding_id}" for finding_id in export.withheld]
        lines.append("")
    return "\n".join(lines)


def fenced(lines: list[str]) -> list[str]:
    """Lines in a fenced block that no line can close: the fence is longer than any backtick run."""
    longest = max((len(run) for line in lines for run in re.findall(r"`+", line)), default=0)
    fence = "`" * max(3, longest + 1)
    return [f"{fence}text", *lines, fence]


def _body(item: ExportedFinding) -> list[str]:
    lines = [
        f"Indicator:   {plain(item.indicator)}",
        f"Category:    {item.category}",
        f"Confidence:  {item.confidence}",
        f"Drafted by:  {item.drafted_by}",
        f"Job:         {item.job_id}",
        f"Approved:    {_time(item.reviewed_at)}",
    ]
    if item.review_note:
        lines.append(f"Note:        {item.review_note}")
    for title, statements in (
        ("Observed facts", item.observed_facts),
        ("Inferences", item.inferences),
        ("Limitations", item.limitations),
    ):
        lines += ["", title, *(f"- {statement}" for statement in statements)]
    lines += ["", "Evidence", *(_evidence_line(e) for e in item.evidence)]
    return lines


def _evidence_line(item: Evidence) -> str:
    return (
        f"- {item.evidence_id}: {item.source} record {plain(item.source_record_id)}, "
        f"{item.indicator_type} {plain(item.indicator_value)}, "
        f"threat type {plain(item.threat_type or 'none')}, observed {_time(item.observed_at)}, "
        f"retrieved {_time(item.retrieved_at)}"
    )


def plain(text: str) -> str:
    """Feed text with control and invisible characters replaced, so it cannot break a line."""
    return "".join(
        "\N{REPLACEMENT CHARACTER}" if unicodedata.category(ch) in {"Cc", "Cf", "Cs"} else ch
        for ch in text
    )


def _time(moment: datetime) -> str:
    return f"{moment.astimezone(UTC):%Y-%m-%d %H:%M} UTC"
