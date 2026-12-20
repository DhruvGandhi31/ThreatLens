from datetime import UTC, date, datetime

import pytest
from pydantic import ValidationError

from agent.schemas import FindingDraft
from agent.tools import (
    MODEL_TOOLS,
    TOOL_NAMES,
    DynamoIndex,
    MemoryIndex,
    Toolbox,
    UnauthorisedToolCall,
    Window,
    fixture_evidence,
)
from pipeline.correlate import correlate
from pipeline.deduplicate import EvidenceStore
from tests.agent_support import draft_arguments, make_evidence
from tests.fakes import FakeReadTable, FakeTable

DAY = Window.day(date(2026, 12, 20))


def test_window_is_a_utc_day_with_a_stable_job_id():
    assert DAY.start == datetime(2026, 12, 20, tzinfo=UTC)
    assert DAY.end == datetime(2026, 12, 21, tzinfo=UTC)
    assert DAY.job_id == "job-20261220T000000Z-20261221T000000Z"
    assert DAY.contains(DAY.start)
    assert not DAY.contains(DAY.end)
    with pytest.raises(ValidationError):
        Window(start=DAY.end, end=DAY.start)


def test_memory_index_keeps_to_the_window():
    inside = make_evidence(record_id="1")
    outside = make_evidence(record_id="2", retrieved_at=datetime(2026, 12, 21, tzinfo=UTC))
    index = MemoryIndex([inside, outside])
    assert index.indicator_ids(DAY) == [inside.indicator_id]
    assert index.observations(inside.indicator_id, DAY) == [inside]
    assert index.indicator_ids(Window.day(date(2026, 12, 19))) == []


def test_lookup_tools_return_the_fixture_evidence():
    evidence = fixture_evidence()
    toolbox = Toolbox(MemoryIndex(evidence))
    indicators = toolbox.search_indicators(DAY)
    assert len(indicators) == 13  # the loader.sh URL is listed by both sources
    found = [item for i in indicators for item in toolbox.get_observations(i, DAY)]
    assert sorted(found, key=lambda e: e.evidence_id) == sorted(
        evidence, key=lambda e: e.evidence_id
    )


def _stored(evidence):
    table = FakeTable()
    store = EvidenceStore(table)
    for item in evidence:
        store.write(item)
    return table


def test_dynamo_index_reads_back_what_the_pipeline_stored():
    evidence = fixture_evidence()
    reader = FakeReadTable(_stored(evidence).items)
    index = DynamoIndex(reader)
    indicators = index.indicator_ids(DAY)
    assert indicators == MemoryIndex(evidence).indicator_ids(DAY)
    found = [item for i in indicators for item in index.observations(i, DAY)]
    assert sorted(found, key=lambda e: e.evidence_id) == sorted(
        evidence, key=lambda e: e.evidence_id
    )
    assert reader.requests > len(indicators) + 1  # the scan took several pages


def test_dynamo_index_uses_the_last_retrieval():
    first = make_evidence(port=8443, confidence=75)
    later = first.model_copy(
        update={"retrieved_at": datetime(2026, 12, 22, 6, tzinfo=UTC), "snapshot_key": "raw/b"}
    )
    index = DynamoIndex(FakeReadTable(_stored([first, later]).items))
    window = Window.day(date(2026, 12, 22))
    assert index.observations(first.indicator_id, window) == [later]
    assert index.indicator_ids(Window.day(date(2026, 12, 19))) == []
    assert index.indicator_ids(Window.day(date(2026, 12, 23))) == []


def test_tool_names_are_the_three_in_the_spec():
    assert TOOL_NAMES == {"search_indicators", "get_observations", "draft_finding"}
    assert MODEL_TOOLS == {"draft_finding"}


@pytest.mark.parametrize(
    "name", ["search_indicators", "get_observations", "shell", "Draft_Finding", "draft_finding "]
)
def test_model_may_call_only_draft_finding(name):
    group = correlate([make_evidence()])[0]
    toolbox = Toolbox(MemoryIndex([]))
    with pytest.raises(UnauthorisedToolCall):
        toolbox.call_from_model(name, draft_arguments(sorted(group.evidence_ids)), group)


def test_draft_finding_validates_against_its_group():
    group = correlate([make_evidence()])[0]
    draft = Toolbox(MemoryIndex([])).call_from_model(
        "draft_finding", draft_arguments(sorted(group.evidence_ids)), group
    )
    assert isinstance(draft, FindingDraft)
