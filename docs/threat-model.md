# Threat model (one page)

Status: covers ingestion, normalisation, dedupe and the AWS pipeline. The pipeline is written but not
deployed yet. This page will be extended when the agent and review app are added.

## Assets

- Integrity of findings: no false "malicious" claims about third parties.
- The reviewer's machine and browser.
- AWS account, its IAM permissions and its budget.
- The evidence index: provenance must stay correct under retries and replays.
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
| Feed text echoed into logs or reasons | Reasons are fixed codes. Function logs carry counts, codes and error types only, and a test checks for fixture text | adapters, normaliser, `pipeline/handler.py` | Done |
| A queue message pointing at another bucket or object, or a swapped snapshot | The message names only a key matching the raw layout; the bucket comes from config; SHA-256 is checked before parsing; 16 MiB cap | `ingestion/snapshots.py`, `pipeline/handler.py` | Done |
| Retries, redelivery or out-of-order snapshots corrupting provenance | Stable IDs and conditional upserts for first and last seen | `pipeline/deduplicate/` | Done |
| A poison message retried forever | Per-message failure reporting; dead-letter queue after 3 receives | `pipeline/handler.py`, Terraform | Deployed; not yet triggered in AWS |
| Over-privileged function or CI role | One role per function, scoped to its own resources; a permissions boundary on every app role; the CI role can only create roles that carry it | `infra/terraform/` | Deployed; CI role not yet used |
| Stored data exposed | S3 public access blocked, TLS-only bucket policies, encryption at rest for S3, SQS and DynamoDB | `infra/terraform/` | Deployed |
| Fixture or licence drift (real data committed) | Synthetic fixtures. A test enforces reserved names and addresses, and SHA-256 pins detect edits | `datasets/fixtures/`, `tests/test_fixtures.py` | Done |
| Prompt injection from feed text steering the agent | Data kept apart from instructions; tool allowlist enforced in code | agent | Planned |
| Hallucinated or unsupported citations | Every `evidence_id` must resolve to the current retrieval set; sampled human check | validator, eval | Planned |
| Live indicators rendered as clickable links | Inert rendering in every output | API, UI, export | Planned |
| Runaway cost | Account-wide AWS Budget emails at USD 5, 10 and 20 actual and a forecast over 20 (alerts, not a stop); 2 runs a day; queue concurrency capped at 2; no public endpoints | `infra/terraform/` | Deployed |
| Runaway LLM cost | Token and call budget per run | agent | Planned |
| Auto-publication or auto-blocking | Human approval required; no blocking action exists | review flow | Planned |
| Leaked AWS credentials | No secrets in the repo. CI uses short-lived OIDC sessions, trusted only for this repository's `aws` environment. The budget email lives in git-ignored tfvars | `.github/workflows/`, bootstrap | Deployed; CI deploy not yet run |
| Leaked abuse.ch Auth-Key | Kept in Secrets Manager, never in code or logs | infra | Planned |
