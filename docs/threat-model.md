# Threat model (one page)

Status: covers ingestion and normalisation, the parts built so far. It will be extended as the cloud
pipeline, agent and review app are added.

## Assets

- Integrity of findings: no false "malicious" claims about third parties.
- The reviewer's machine and browser.
- AWS account and budget (once cloud components exist).
- abuse.ch access under its terms.

## Trust boundaries

1. **Feed responses are untrusted.** Every field, including indicators, tags, reporter names and
   descriptions, may be malformed, oversized or adversarial (for example, prompt-injection text).
2. **Indicators point at hostile infrastructure.** Visiting, resolving or downloading them is
   itself a risk.
3. **LLM output is untrusted** (planned): it will be validated against the schema and the evidence
   set.

## Threats and controls

| Threat | Control | Where | Status |
|---|---|---|---|
| Touching listed infrastructure (fetch, DNS, download) | Normalisation is pure text processing. Every test runs with sockets blocked. No network tool exists | `pipeline/normalise/`, `tests/conftest.py` | Done |
| Malformed or oversized feed data crashes ingestion | Pydantic validation per entry, length caps, per-entry rejection, `FeedError` for a bad envelope | `ingestion/adapters/` | Done |
| Look-alike or ambiguous indicators (bidi overrides, zero-width characters, `user@host` tricks, backslashes, octal IPs) | Rejected, or the real host is extracted the way browsers do | `pipeline/normalise/` | Done |
| Feed text echoed into logs or reasons | Rejection and normalisation reasons are fixed codes | adapters, normaliser | Done |
| Fixture or licence drift (real data committed) | Synthetic fixtures. A test enforces reserved names and addresses, and SHA-256 pins detect edits | `datasets/fixtures/`, `tests/test_fixtures.py` | Done |
| Prompt injection from feed text steering the agent | Data kept apart from instructions; tool allowlist enforced in code | agent | Planned |
| Hallucinated or unsupported citations | Every `evidence_id` must resolve to the current retrieval set; sampled human check | validator, eval | Planned |
| Live indicators rendered as clickable links | Inert rendering in every output | API, UI, export | Planned |
| Runaway cost | Token and call budget per run; AWS Budget alert | agent, Terraform | Planned |
| Auto-publication or auto-blocking | Human approval required; no blocking action exists | review flow | Planned |
| Leaked credentials | No secrets in the repo; Auth-Key in Secrets Manager; OIDC for CI | infra | Planned |
