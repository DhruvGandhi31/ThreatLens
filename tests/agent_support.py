"""Builders and a scripted model provider for the agent tests. No network, no model."""

import hashlib
import re
from collections.abc import Callable
from datetime import UTC, datetime

from agent.providers import ModelReply, ModelRequest, ToolCall
from ingestion.adapters.base import IndicatorType
from pipeline.deduplicate import Evidence

JOB_ID = "job-20261220T000000Z-20261221T000000Z"
EVIDENCE_ID = re.compile(r"ev_[0-9a-f]{24}")


def _hex(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:24]


def make_evidence(
    value: str = "http://a.example/x",
    indicator_type: IndicatorType = IndicatorType.URL,
    source: str = "urlhaus",
    record_id: str = "1",
    **overrides: object,
) -> Evidence:
    fields: dict[str, object] = {
        "evidence_id": "ev_" + _hex(source, record_id),
        "indicator_id": "ind_" + _hex(str(indicator_type), value),
        "indicator_type": indicator_type,
        "indicator_value": value,
        "host": "a.example" if indicator_type is IndicatorType.URL else None,
        "port": None,
        "source": source,
        "source_record_id": record_id,
        "content_hash": "0" * 64,
        "raw_value": value,
        "observed_at": datetime(2026, 12, 19, 8, 0, tzinfo=UTC),
        "retrieved_at": datetime(2026, 12, 20, tzinfo=UTC),
        "snapshot_key": "raw/test.json",
        "synthetic": True,
        "threat_type": "malware_download",
        "malware": None,
        "status": "online",
        "confidence": None,
        "reporter": None,
        "tags": (),
    }
    return Evidence.model_validate(fields | overrides)


def draft_arguments(evidence_ids: list[str], **overrides: object) -> dict[str, object]:
    arguments: dict[str, object] = {
        "category": "malware_distribution",
        "confidence": "low",
        "observed_facts": ["URLhaus lists the URL as malware_download."],
        "inferences": ["The host may have delivered malware."],
        "evidence_ids": evidence_ids,
        "limitations": ["Listed by one source only."],
    }
    return arguments | overrides


def tool_reply(
    arguments: object,
    name: str = "draft_finding",
    stop_reason: str = "tool_use",
    input_tokens: int = 1200,
    output_tokens: int = 300,
) -> ModelReply:
    return ModelReply(
        stop_reason=stop_reason,
        tool_calls=(ToolCall(name=name, arguments=arguments),),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )


def cited_ids(request: ModelRequest) -> list[str]:
    """Evidence IDs in the request's evidence block, in order."""
    return EVIDENCE_ID.findall(request.user)


class ScriptedProvider:
    name = "scripted"

    def __init__(self, respond: Callable[[ModelRequest], ModelReply]) -> None:
        self._respond = respond
        self.requests: list[ModelRequest] = []

    def complete(self, request: ModelRequest) -> ModelReply:
        self.requests.append(request)
        return self._respond(request)


def valid_reply(request: ModelRequest) -> ModelReply:
    return tool_reply(draft_arguments(cited_ids(request)))
