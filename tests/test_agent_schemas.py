from typing import get_args

import pytest
from pydantic import ValidationError

from agent.schemas import (
    Category,
    Confidence,
    DraftRejected,
    Finding,
    FindingDraft,
    finding_id,
    validate_draft,
)
from agent.tools import DRAFT_FINDING_TOOL
from tests.agent_support import JOB_ID, draft_arguments

EV_A = "ev_" + "a" * 24
EV_B = "ev_" + "b" * 24
RETRIEVED = frozenset({EV_A, EV_B})
RIGHT_TO_LEFT_OVERRIDE = chr(0x202E)


def test_valid_draft_is_accepted():
    draft = validate_draft(draft_arguments([EV_A, EV_B]), RETRIEVED)
    assert draft.evidence_ids == (EV_A, EV_B)
    assert draft.category == "malware_distribution"


def test_statements_are_trimmed():
    draft = validate_draft(draft_arguments([EV_A], observed_facts=["  fact  "]), RETRIEVED)
    assert draft.observed_facts == ("fact",)


@pytest.mark.parametrize(
    ("written", "stored"),
    [
        ("-  ThreatFox lists", "ThreatFox lists"),
        ("+ThreatFox lists", "ThreatFox lists"),
        ("-URLhaus lists", "URLhaus lists"),
        ("* URLhaus lists", "URLhaus lists"),
        ("URLhaus lists - twice", "URLhaus lists - twice"),
        ("**URLhaus** lists", "**URLhaus** lists"),
    ],
)
def test_one_leading_list_marker_is_dropped(written, stored):
    draft = validate_draft(draft_arguments([EV_A], observed_facts=[written]), RETRIEVED)
    assert draft.observed_facts == (stored,)


@pytest.mark.parametrize(
    "overrides",
    [
        {"review_status": "approved"},  # the model may not set review fields
        {"finding_id": "finding-001"},
        {"category": "malicious"},
        {"confidence": "certain"},
        {"evidence_ids": []},
        {"evidence_ids": ["fixture-001"]},
        {"observed_facts": []},
        {"limitations": []},
        {"observed_facts": ["x" * 501]},
        {"observed_facts": ["- "]},  # nothing left once the marker is dropped
        {"observed_facts": [f"Benign{RIGHT_TO_LEFT_OVERRIDE}gnp.exe"]},
        {"inferences": ["line one\nline two"]},
        {"observed_facts": ["fact"] * 11},
    ],
)
def test_draft_outside_the_schema_is_rejected(overrides):
    with pytest.raises(DraftRejected) as caught:
        validate_draft(draft_arguments([EV_A]) | overrides, RETRIEVED)
    assert caught.value.reason == "schema"


@pytest.mark.parametrize("arguments", [None, "draft", [EV_A], {}])
def test_non_object_input_is_rejected(arguments):
    with pytest.raises(DraftRejected) as caught:
        validate_draft(arguments, RETRIEVED)
    assert caught.value.reason == "schema"


def test_evidence_cited_twice_is_rejected():
    with pytest.raises(DraftRejected) as caught:
        validate_draft(draft_arguments([EV_A, EV_A]), RETRIEVED)
    assert caught.value.reason == "duplicate_evidence"


def test_evidence_outside_the_retrieval_set_is_rejected():
    with pytest.raises(DraftRejected) as caught:
        validate_draft(draft_arguments([EV_A, "ev_" + "c" * 24]), RETRIEVED)
    assert caught.value.reason == "unknown_evidence"


def test_tool_schema_matches_the_draft_model():
    schema = DRAFT_FINDING_TOOL["input_schema"]
    assert set(schema["properties"]) == set(FindingDraft.model_fields)
    assert set(schema["required"]) == set(FindingDraft.model_fields)
    assert schema["additionalProperties"] is False
    assert schema["properties"]["category"]["enum"] == list(get_args(Category))
    assert schema["properties"]["confidence"]["enum"] == list(get_args(Confidence))


def _finding(**overrides: object) -> Finding:
    fields: dict[str, object] = {
        "finding_id": finding_id(JOB_ID, "host:a.example"),
        "job_id": JOB_ID,
        "indicator": "a.example",
        "category": "malware_distribution",
        "confidence": "low",
        "observed_facts": ("fact",),
        "inferences": (),
        "evidence_ids": (EV_A,),
        "limitations": ("limit",),
        "drafted_by": "baseline",
    }
    return Finding.model_validate(fields | overrides)


def test_findings_are_always_pending():
    assert _finding().review_status == "pending"
    with pytest.raises(ValidationError):
        _finding(review_status="approved")


@pytest.mark.parametrize(
    "overrides", [{"job_id": "../../etc"}, {"finding_id": "finding-001"}, {"extra": 1}]
)
def test_finding_ids_follow_fixed_patterns(overrides):
    with pytest.raises(ValidationError):
        _finding(**overrides)


def test_finding_id_is_stable_per_job_and_group():
    first = finding_id(JOB_ID, "host:a.example")
    assert first == finding_id(JOB_ID, "host:a.example")
    assert first != finding_id(JOB_ID, "host:b.example")
    assert first != finding_id("job-20261221T000000Z-20261222T000000Z", "host:a.example")
