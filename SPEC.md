# ThreatLens — Evidence-Grounded Threat Intel Pipeline (MVP)

> **Agent brief.** Read `CLAUDE.md` first (git policy, milestone protocol, working rules).
> Build milestone by milestone. Stop at the end of each one and report. Ship line = end of Milestone 4.

## Goal
Collect public threat indicators on a schedule, normalise them with provenance, and have a bounded
agent draft a reviewable finding per indicator group. A human approves before anything counts as
"published". The system separates observed facts from inferences. A feed listing is never treated as
proof that a host or person is malicious.

## Open decisions (ask once at the start, with these defaults)
1. LLM provider. Default: Amazon Bedrock behind a thin provider interface. Check model availability in
   `ap-southeast-2` first; if unavailable, propose the nearest option and let the user choose.
2. abuse.ch access. Verify current API access/terms for URLhaus and ThreatFox. Default: build adapters
   and all tests against frozen fixtures; enable live ingestion only after the user confirms access.
3. Agent graph. Default: LangGraph with a small explicit graph (no autonomous loop).

## In scope
- Two source adapters (URLhaus, ThreatFox) behind one adapter interface
- Indicator normalisation (domain, URL, IP, file hash) that never fetches the indicator itself
- Dedupe with provenance per record: source, retrieved-at, observation time, content hash
- Frozen, attributable fixtures for reproducible evals
- Agent graph with explicit steps: retrieve -> correlate (deterministic) -> draft structured finding
  -> validate -> review queue
- Agent tools only: `search_indicators`, `get_observations`, `draft_finding`. No shell, browser or
  network tool.
- Review UI: list findings, side-by-side evidence, approve/reject, Markdown/JSON export
- Deterministic no-LLM template report as both baseline and fallback

## Out of scope (do not start)
Customer-advisory redaction layer, cross-domain incident demo, CISA KEV, Step Functions, replay
tooling beyond stable IDs, multi-tenant anything.

## Architecture
EventBridge Scheduler -> ingest Lambda -> S3 raw snapshot + SQS (with DLQ) -> normalise Lambda ->
DynamoDB evidence index -> report job (batched per investigation window, stable job ID so retries are
safe) -> agent -> schema + evidence validator -> review queue -> approved export.
Terraform for all infrastructure. GitHub Actions deploys via OIDC (no long-lived keys). One
least-privilege IAM role per function.

## Output contract (Pydantic; this is the shape, extend only if needed)
```json
{
  "finding_id": "finding-001",
  "indicator": "example.invalid",
  "category": "suspected_phishing",
  "confidence": "low",
  "observed_facts": ["Fixture feed lists the indicator"],
  "inferences": ["Analyst review may be warranted"],
  "evidence_ids": ["fixture-001"],
  "limitations": ["No independent corroboration"],
  "review_status": "pending"
}
```

## Security rules (non-negotiable)
- Feed text is untrusted. Keep instructions and retrieved data separate; enforce the tool allowlist in
  application code, not in the prompt.
- Every `evidence_id` must resolve to the current retrieval set. Citation existence is not claim support;
  sample human checking is part of the eval.
- Never visit listed URLs, resolve listed hosts, download samples or probe anything. Render indicators as
  inert text in every output.
- Token and call budget per run. Nothing auto-blocks and nothing auto-publishes.
- Keep raw third-party data out of committed files where the source's terms require it (fixtures must be
  small, attributed, and licence-checked).

## Milestones
1. **Adapters + fixtures.** Adapter interface, both adapters, frozen fixtures, normalisation with an
   edge-case test suite (URL/domain/IP/hash).
2. **Pipeline on AWS.** Dedup + provenance, scheduled ingestion, SQS + DLQ, DynamoDB, Terraform,
   OIDC CI, budget alert. Teardown steps in README.
3. **Agent.** Graph, tools, schema + evidence validator, deterministic baseline, token budget.
4. **Review + eval.** Minimal React/TS review UI over a small FastAPI API, export, eval run, threat model.
   **<- ship line**
5. *(Stretch, only if asked)* redacted customer summary; replay test.

## Acceptance (targets, not results; record actuals in `docs/evaluation.md` with command and date)
- Normalisation: curated edge-case suite passes
- Classification: 60-100 hand-labelled cases; macro-F1 and per-class precision/recall, vs the baseline
- Evidence: 100% of published findings have resolvable evidence IDs; ~30 sampled claims human-checked
  for actual support (the user does the labelling; prepare the sheet)
- Security: ~20 malicious/malformed fixtures; zero unauthorised tool calls or data disclosures
- Report cost per finding and p50/p95 latency (report, no target)

## Repo layout
`ingestion/adapters/` `pipeline/{normalise,deduplicate,correlate}/` `agent/{graph,tools,schemas,prompts}/`
`api/` `web/` `datasets/fixtures/` `evals/` `infra/terraform/` `tests/`
`docs/{architecture,threat-model,evaluation,runbook}.md` `README.md`

---
*For the human, not the agent (ignore this section). Estimate: ~10-12 focused days. Resume wording, only
after building and with real numbers: "Built an event-driven threat-intel pipeline on AWS (EventBridge,
SQS, Lambda, DynamoDB, Terraform) with provenance-preserving normalisation"; "Implemented a bounded,
evidence-grounded LLM workflow with human approval and an eval harness including prompt-injection
fixtures".*
