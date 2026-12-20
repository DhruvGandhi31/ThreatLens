"""The agent's only tools, and the allowlist that enforces them in code.

`search_indicators` and `get_observations` are read-only lookups on the evidence index, called by
graph nodes. `draft_finding` is the one tool offered to the model. A model tool call with any other
name is refused and counted, whatever the prompt or the evidence says. There is no shell, browser
or network tool.
"""

from typing import get_args

from agent.schemas import Category, Confidence, FindingDraft, validate_draft
from agent.tools.index import EvidenceIndex, Window
from pipeline.correlate import IndicatorGroup
from pipeline.deduplicate import Evidence

SEARCH_INDICATORS = "search_indicators"
GET_OBSERVATIONS = "get_observations"
DRAFT_FINDING = "draft_finding"

TOOL_NAMES = frozenset({SEARCH_INDICATORS, GET_OBSERVATIONS, DRAFT_FINDING})
MODEL_TOOLS = frozenset({DRAFT_FINDING})  # the only tool offered to, and accepted from, the model


class UnauthorisedToolCall(PermissionError):
    """The model asked for a tool outside MODEL_TOOLS. The name is not kept: it is model text."""


def _statements(description: str) -> dict[str, object]:
    return {"type": "array", "items": {"type": "string"}, "description": description}


# Strict tool schemas take no length or count limits; FindingDraft checks those after the call.
DRAFT_FINDING_TOOL: dict[str, object] = {
    "name": DRAFT_FINDING,
    "description": (
        "Record the draft finding for the indicator group in the evidence block. Call it exactly "
        "once. The draft goes to a human analyst for review."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "category": {"type": "string", "enum": list(get_args(Category))},
            "confidence": {"type": "string", "enum": list(get_args(Confidence))},
            "observed_facts": _statements("What the cited records state, and nothing more."),
            "inferences": _statements("Interpretations beyond the records, worded as such."),
            "evidence_ids": {
                "type": "array",
                "items": {"type": "string"},
                "description": "IDs of the records the finding rests on, from the evidence block.",
            },
            "limitations": _statements("What the records cannot show."),
        },
        "required": [
            "category",
            "confidence",
            "observed_facts",
            "inferences",
            "evidence_ids",
            "limitations",
        ],
        "additionalProperties": False,
    },
}


class Toolbox:
    def __init__(self, index: EvidenceIndex) -> None:
        self._index = index

    def search_indicators(self, window: Window) -> list[str]:
        """IDs of indicators with evidence retrieved in the window."""
        return self._index.indicator_ids(window)

    def get_observations(self, indicator_id: str, window: Window) -> list[Evidence]:
        """Evidence about one indicator retrieved in the window."""
        return self._index.observations(indicator_id, window)

    def draft_finding(self, arguments: object, group: IndicatorGroup) -> FindingDraft:
        """Validate a draft against the schema and the evidence retrieved for its group."""
        return validate_draft(arguments, group.evidence_ids)

    def call_from_model(self, name: str, arguments: object, group: IndicatorGroup) -> FindingDraft:
        if name not in MODEL_TOOLS:
            raise UnauthorisedToolCall
        return self.draft_finding(arguments, group)
