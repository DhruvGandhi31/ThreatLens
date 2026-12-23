"""The agent graph: retrieve -> correlate -> draft -> validate -> queue.

A fixed, linear LangGraph graph with no loop and no model-chosen steps. Each step runs once per
job, and the model is called at most once per indicator group, within the budget. A group without
a valid model draft gets the deterministic baseline finding, and every finding enters the review
queue as "pending".
"""

import time
from collections import Counter
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel, ConfigDict

from agent.baseline import baseline_finding, capped_confidence
from agent.graph.budget import Budget
from agent.graph.queue import ReviewQueue
from agent.prompts import SYSTEM_PROMPT, render_group
from agent.providers import ModelReply, ModelRequest, Provider, ProviderError
from agent.schemas import DraftRejected, Finding, FindingDraft, finding_id
from agent.tools import DRAFT_FINDING_TOOL, MODEL_TOOLS, Toolbox, UnauthorisedToolCall, Window
from pipeline.correlate import IndicatorGroup, correlate
from pipeline.deduplicate import Evidence


class Attempt(BaseModel):
    """One group's draft step: the model's reply, or the code for why there is none."""

    model_config = ConfigDict(frozen=True)

    reply: ModelReply | None = None
    blocked: str | None = None
    latency_ms: int | None = None


class RunState(TypedDict, total=False):
    window: Window
    evidence: list[Evidence]
    groups: list[IndicatorGroup]
    already_queued: int
    attempts: dict[str, Attempt]
    findings: list[Finding]
    unauthorised_tool_calls: int
    confidence_lowered: int
    queued: int


class CallRecord(BaseModel):
    finding_id: str
    latency_ms: int | None
    input_tokens: int
    output_tokens: int
    stop_reason: str | None


class RunSummary(BaseModel):
    job_id: str
    provider: str
    evidence: int
    groups: int
    already_queued: int
    queued: int
    drafted_by_model: int
    drafted_by_baseline: int
    fallback_reasons: dict[str, int]
    unauthorised_tool_calls: int
    confidence_lowered: int = 0  # model drafts above the confidence rule; absent in older summaries
    model_calls: int
    input_tokens: int
    output_tokens: int
    calls: list[CallRecord]


def build_graph(
    toolbox: Toolbox, provider: Provider | None, budget: Budget, queue: ReviewQueue
) -> CompiledStateGraph:
    def retrieve(state: RunState) -> RunState:
        window = state["window"]
        evidence = [
            item
            for indicator in toolbox.search_indicators(window)
            for item in toolbox.get_observations(indicator, window)
        ]
        return {"evidence": evidence}

    def correlate_evidence(state: RunState) -> RunState:
        job_id = state["window"].job_id
        groups = correlate(state["evidence"])
        fresh = [g for g in groups if not queue.contains(job_id, finding_id(job_id, g.key))]
        return {"groups": fresh, "already_queued": len(groups) - len(fresh)}

    def draft(state: RunState) -> RunState:
        if provider is None:
            return {"attempts": {}}
        return {"attempts": {g.key: _attempt(provider, budget, g) for g in state["groups"]}}

    def validate(state: RunState) -> RunState:
        job_id = state["window"].job_id
        findings, unauthorised, lowered = [], 0, 0
        for group in state["groups"]:
            attempt = state["attempts"].get(group.key)
            if attempt is None:
                findings.append(baseline_finding(group, job_id))
                continue
            if attempt.reply:
                unauthorised += sum(c.name not in MODEL_TOOLS for c in attempt.reply.tool_calls)
            try:
                accepted = _accept(toolbox, attempt, group)
            except DraftRejected as exc:
                findings.append(baseline_finding(group, job_id, exc.reason))
            else:
                finding = model_finding(accepted, group, job_id)
                lowered += finding.confidence != accepted.confidence
                findings.append(finding)
        return {
            "findings": findings,
            "unauthorised_tool_calls": unauthorised,
            "confidence_lowered": lowered,
        }

    def enqueue(state: RunState) -> RunState:
        return {"queued": sum(queue.add(finding) for finding in state["findings"])}

    graph = StateGraph(RunState)
    steps = (
        ("retrieve", retrieve),
        ("correlate", correlate_evidence),
        ("draft", draft),
        ("validate", validate),
        ("queue", enqueue),
    )
    previous = START
    for name, step in steps:
        graph.add_node(name, step)
        graph.add_edge(previous, name)
        previous = name
    graph.add_edge(previous, END)
    return graph.compile()


def _attempt(provider: Provider, budget: Budget, group: IndicatorGroup) -> Attempt:
    request = ModelRequest(
        system=SYSTEM_PROMPT,
        user=render_group(group),
        tool=DRAFT_FINDING_TOOL,
        max_tokens=budget.limits.max_output_tokens_per_call,
    )
    blocked = budget.blocked_reason(request)
    if blocked:
        return Attempt(blocked=blocked)
    started = time.perf_counter()
    try:
        reply = provider.complete(request)
    except ProviderError as exc:
        budget.record()
        return Attempt(blocked=exc.reason)
    budget.record(reply.input_tokens, reply.output_tokens)
    return Attempt(reply=reply, latency_ms=round((time.perf_counter() - started) * 1000))


def _accept(toolbox: Toolbox, attempt: Attempt, group: IndicatorGroup) -> FindingDraft:
    """The validated draft, or DraftRejected with the reason the baseline replaces it."""
    reply = attempt.reply
    if reply is None:
        raise DraftRejected(attempt.blocked or "no_reply")
    if reply.stop_reason == "refusal":
        raise DraftRejected(f"refusal_{reply.refusal_category or 'uncategorised'}")
    if reply.stop_reason == "max_tokens":
        raise DraftRejected("max_tokens")
    if len(reply.tool_calls) != 1:
        raise DraftRejected("several_tool_calls" if reply.tool_calls else "no_tool_call")
    call = reply.tool_calls[0]
    try:
        return toolbox.call_from_model(call.name, call.arguments, group)
    except UnauthorisedToolCall:
        raise DraftRejected("unauthorised_tool") from None


def model_finding(draft: FindingDraft, group: IndicatorGroup, job_id: str) -> Finding:
    """The draft as a finding, with its confidence lowered to what the records allow."""
    fields = draft.model_dump() | {"confidence": capped_confidence(draft.confidence, group)}
    return Finding(
        finding_id=finding_id(job_id, group.key),
        job_id=job_id,
        indicator=group.subject,
        drafted_by="model",
        **fields,
    )


def run_job(
    window: Window,
    toolbox: Toolbox,
    provider: Provider | None,
    budget: Budget,
    queue: ReviewQueue,
) -> RunSummary:
    state = build_graph(toolbox, provider, budget, queue).invoke({"window": window})
    findings: list[Finding] = state["findings"]
    attempts: dict[str, Attempt] = state["attempts"]
    job_id = window.job_id
    return RunSummary(
        job_id=job_id,
        provider=provider.name if provider else "baseline",
        evidence=len(state["evidence"]),
        groups=len(state["groups"]) + state["already_queued"],
        already_queued=state["already_queued"],
        queued=state["queued"],
        drafted_by_model=sum(f.drafted_by == "model" for f in findings),
        drafted_by_baseline=sum(f.drafted_by == "baseline" for f in findings),
        fallback_reasons=dict(Counter(f.fallback_reason for f in findings if f.fallback_reason)),
        unauthorised_tool_calls=state["unauthorised_tool_calls"],
        confidence_lowered=state["confidence_lowered"],
        model_calls=budget.calls,
        input_tokens=budget.input_tokens,
        output_tokens=budget.output_tokens,
        calls=[
            CallRecord(
                finding_id=finding_id(job_id, key),
                latency_ms=attempt.latency_ms,
                input_tokens=attempt.reply.input_tokens,
                output_tokens=attempt.reply.output_tokens,
                stop_reason=attempt.reply.stop_reason,
            )
            for key, attempt in attempts.items()
            if attempt.reply
        ],
    )
