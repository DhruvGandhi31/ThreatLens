# Threat model (one page)

Status: Milestone 1 scope (ingestion and normalisation). Completed in Milestone 4.

## Assets

- Integrity of findings: no false "malicious" claims about third parties.
- The reviewer's machine and browser.
- AWS account and budget (Milestone 2 onward).
- abuse.ch access under its terms.

## Trust boundaries

1. **Feed responses are untrusted.** Every field, including indicators, tags, reporter names and
   descriptions, may be malformed, oversized or adversarial (for example, prompt-injection text).
2. **Indicators point at hostile infrastructure.** Visiting, resolving or downloading them is
   itself a risk.
3. **LLM output is untrusted** (Milestone 3): validated against the schema and the evidence set.

## Threats and controls

| Threat | Control | Where | Status |
|---|---|---|---|
| Touching listed infrastructure (fetch, DNS, download) | Normalisation is pure text processing. Every test runs with sockets blocked. No network tool exists | `pipeline/normalise/`, `tests/conftest.py` | M1 done |
| Malformed or oversized feed data crashes ingestion | Pydantic validation per entry, length caps, per-entry rejection, `FeedError` for a bad envelope | `ingestion/adapters/` | M1 done |
| Look-alike or ambiguous indicators (bidi overrides, zero-width characters, `user@host` tricks, backslashes, octal IPs) | Rejected, or the real host is extracted the way browsers do | `pipeline/normalise/` | M1 done |
| Feed text echoed into logs or reasons | Rejection and normalisation reasons are fixed codes | adapters, normaliser | M1 done |
| Fixture or licence drift (real data committed) | Synthetic fixtures. A test enforces reserved names and addresses, and SHA-256 pins detect edits | `datasets/fixtures/`, `tests/test_fixtures.py` | M1 done |
| Prompt injection from feed text steering the agent | Data kept apart from instructions; tool allowlist enforced in code | agent | M3 |
| Hallucinated or unsupported citations | Every `evidence_id` must resolve to the current retrieval set; sampled human check | validator, eval | M3/M4 |
| Live indicators rendered as clickable links | Inert rendering in every output | API, UI, export | M3/M4 |
| Runaway cost | Token and call budget per run; AWS Budget alert | agent, Terraform | M2/M3 |
| Auto-publication or auto-blocking | Human approval required; no blocking action exists | review flow | M4 |
| Leaked credentials | No secrets in the repo; Auth-Key in Secrets Manager; OIDC for CI | infra | M2 |
