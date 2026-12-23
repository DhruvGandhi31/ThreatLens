"""Deterministic template report, with no model: the baseline the model is measured against, and
the fallback whenever a model draft is refused, invalid or over budget.

Only fields with a known meaning are used. Free feed text (tags, reporter, an unknown threat type)
is never copied into a finding, so a hostile feed entry cannot put words into it; a malware family
name is copied only if it looks like one.
"""

import re
from collections import Counter
from datetime import UTC

from agent.schemas import Category, Confidence, Finding, finding_id
from ingestion.adapters.base import IndicatorType
from pipeline.correlate import IndicatorGroup
from pipeline.deduplicate import Evidence

CATEGORY_BY_THREAT_TYPE: dict[str, Category] = {
    "malware_download": "malware_distribution",
    "payload_delivery": "malware_distribution",
    "botnet_cc": "command_and_control",
    "payload": "malware_sample",
}
# Tie-break when records disagree: the more specific role first.
_PRIORITY: tuple[Category, ...] = ("command_and_control", "malware_distribution", "malware_sample")
_STATUSES = frozenset({"online", "offline", "unknown"})
_FAMILY = re.compile(r"(?=.{1,40}$)[A-Za-z0-9][A-Za-z0-9._-]*(?: [A-Za-z0-9._-]+){0,2}")
_SOURCE_LABELS = {"urlhaus": "URLhaus", "threatfox": "ThreatFox"}

_INFERENCES: dict[Category, str] = {
    "malware_distribution": "The host may have delivered malware when it was listed.",
    "command_and_control": "The host may have served as malware command-and-control when listed.",
    "malware_sample": "The file may be malware.",
    "suspected_phishing": "The host may have hosted a phishing page when it was listed.",
    "insufficient_evidence": "The records do not name a known threat type.",
}
FEED_ONLY = "Based only on third-party feed listings; nothing was fetched, resolved or verified."
SINGLE_SOURCE = "Listed by one source only, with no independent corroboration."
SYNTHETIC = "Built from synthetic fixture data, not real observations."


def baseline_finding(
    group: IndicatorGroup, job_id: str, fallback_reason: str | None = None
) -> Finding:
    category = category_of(group)
    return Finding(
        finding_id=finding_id(job_id, group.key),
        job_id=job_id,
        indicator=group.subject,
        category=category,
        confidence="medium" if len(group.sources) > 1 else "low",
        observed_facts=tuple(_fact(item) for item in group.evidence),
        inferences=(_INFERENCES[category],),
        evidence_ids=tuple(item.evidence_id for item in group.evidence),
        limitations=_limitations(group),
        drafted_by="baseline",
        fallback_reason=fallback_reason,
    )


_CONFIDENCE_ORDER: tuple[Confidence, ...] = ("low", "medium", "high")
HIGH_MIN_RECORDS = 3


def confidence_cap(group: IndicatorGroup) -> Confidence:
    """The highest confidence the records allow: the rule in the system prompt, in code.

    One source: low. Both sources: medium. High only when at least three records from both sources
    all name a known threat type and all map to the same role, so nothing conflicts.
    """
    if len(group.sources) < 2:
        return "low"
    roles = {
        CATEGORY_BY_THREAT_TYPE.get(item.threat_type) if item.threat_type else None
        for item in group.evidence
    }
    if len(group.evidence) >= HIGH_MIN_RECORDS and len(roles) == 1 and None not in roles:
        return "high"
    return "medium"


def capped_confidence(confidence: Confidence, group: IndicatorGroup) -> Confidence:
    return min(confidence, confidence_cap(group), key=_CONFIDENCE_ORDER.index)


def category_of(group: IndicatorGroup) -> Category:
    """The category most records map to; ties go to the more specific role."""
    counts = Counter(
        CATEGORY_BY_THREAT_TYPE[item.threat_type]
        for item in group.evidence
        if item.threat_type in CATEGORY_BY_THREAT_TYPE
    )
    if not counts:
        return "insufficient_evidence"
    return max(_PRIORITY, key=lambda category: (counts[category], -_PRIORITY.index(category)))


def _fact(item: Evidence) -> str:
    port = ""
    if item.port is not None and item.indicator_type is not IndicatorType.URL:
        port = f" port {item.port}"
    details = []
    if item.malware and _FAMILY.fullmatch(item.malware):
        details.append(f"malware family {item.malware}")
    if item.status in _STATUSES:
        details.append(f"status {item.status} when retrieved")
    if item.confidence is not None:
        details.append(f"feed confidence {item.confidence}%")
    details.append(f"feed time {item.observed_at.astimezone(UTC):%Y-%m-%d %H:%M} UTC")
    return (
        f"{_SOURCE_LABELS[item.source]} lists {item.indicator_type} {item.indicator_value}{port} "
        f"as {_threat(item.threat_type)} ({', '.join(details)})."
    )


def _threat(threat_type: str | None) -> str:
    if threat_type is None:
        return "no threat type"
    return threat_type if threat_type in CATEGORY_BY_THREAT_TYPE else "an unrecognised threat type"


def _limitations(group: IndicatorGroup) -> tuple[str, ...]:
    limitations = [FEED_ONLY]
    if len(group.sources) == 1:
        limitations.append(SINGLE_SOURCE)
    if any(item.synthetic for item in group.evidence):
        limitations.append(SYNTHETIC)
    return tuple(limitations)
