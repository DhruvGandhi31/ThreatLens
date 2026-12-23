# Threat model (one page)

Status: covers ingestion, normalisation, dedupe, the AWS pipeline (tested in AWS on sample data, then taken down),
the report agent and the review app (both run locally). Model runs so far used older Claude models
on synthetic data (see evaluation.md).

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
3. **LLM output is untrusted.** Tool calls are checked against an allowlist in code, and drafts
   against the schema and the group's evidence. Anything that fails gets the template finding.
4. **Model providers see feed data.** Bedrock requests go through the AU profile (Sydney and
   Melbourne only); Ollama runs on the local machine.
5. **The review app has no login.** Anything that can reach it can approve a finding, so it listens
   on 127.0.0.1 only and guards against the reviewer's own browser being used against it.

## Threats and controls

| Threat | Control | Where | Status |
|---|---|---|---|
| Touching listed infrastructure (fetch, DNS, download) | Normalisation is pure text processing. Every test runs with sockets blocked. No network tool exists | `pipeline/normalise/`, `tests/conftest.py` | Done |
| Malformed or oversized feed data crashes ingestion | Pydantic validation per entry, length caps, per-entry rejection, `FeedError` for a bad envelope | `ingestion/adapters/` | Done |
| Look-alike or ambiguous indicators (bidi overrides, zero-width characters, `user@host` tricks, backslashes, octal IPs) | Rejected, or the real host is extracted the way browsers do | `pipeline/normalise/` | Done |
| Feed text echoed into logs or reasons | Reasons are fixed codes. Function logs carry counts, codes and error types only, and a test checks for fixture text | adapters, normaliser, `pipeline/handler.py` | Done |
| A queue message pointing at another bucket or object, or a swapped snapshot | The message names only a key matching the raw layout; the bucket comes from config; SHA-256 is checked before parsing; 16 MiB cap | `ingestion/snapshots.py`, `pipeline/handler.py` | Done |
| Retries, redelivery or out-of-order snapshots corrupting provenance | Stable IDs and conditional upserts for first and last seen | `pipeline/deduplicate/` | Done |
| A poison message retried forever | Per-message failure reporting; dead-letter queue after 3 receives | `pipeline/handler.py`, Terraform | Tested in AWS; never triggered there |
| Over-privileged function or CI role | One role per function, scoped to its own resources; a permissions boundary on every app role; the CI role can only create roles that carry it | `infra/terraform/` | Built; tested in AWS; the CI role and boundary stay deployed |
| Stored data exposed | S3 public access blocked, TLS-only bucket policies, encryption at rest for S3, SQS and DynamoDB | `infra/terraform/` | Built; tested in AWS |
| Fixture or licence drift (real data committed) | Synthetic fixtures. A test enforces reserved names and addresses, and SHA-256 pins detect edits | `datasets/fixtures/`, `tests/test_fixtures.py` | Done |
| Prompt injection from feed text steering the agent | Instructions only in the system prompt; feed data only in an escaped JSON block, which feed text cannot close; the model is offered one tool; the template never copies free feed text | `agent/prompts/`, `agent/baseline.py` | Built; tested with simulated replies; 20 of 20 security eval cases passed with Haiku 4.5 and Sonnet 4.6 (synthetic) |
| Model calls a tool it should not (search, shell, network) | Only `draft_finding` is accepted, checked in code; anything else is counted and the template finding is used. No shell, browser or network tool exists | `agent/tools/toolbox.py` | Built |
| Model output sets its own status or IDs | The draft schema forbids extra fields; the application sets IDs, the indicator and `review_status` `pending` | `agent/schemas/` | Built |
| A finding overstating its confidence | Confidence lowered in code to what the records allow: one source low, both medium, high only for three or more consistent records | `agent/baseline.py`, `agent/graph/graph.py` | Built; tested; eval re-run below (synthetic) |
| Hallucinated or unsupported citations | Every cited `evidence_id` must be unique and in the group's retrieved evidence, or the draft is rejected; sampled human check of claim support | `agent/schemas/validate.py`, eval | Validator built; 30-claim sheet drawn, owner's check pending |
| Hidden text in a finding (bidi overrides, zero-width or control characters) | Rejected in every model-written statement | `agent/schemas/finding.py` | Built |
| A retried job duplicating findings or repeating paid calls | Stable job and finding IDs; write-once queue files; queued groups are skipped before drafting | `agent/graph/` | Built |
| Feed or model text attacking the reviewer (script, HTML, live links) | The screen renders all such text as React text; a Content-Security-Policy allows same-origin scripts only and no framing; Markdown export keeps it in fenced text blocks; JSON export is data | `web/src/`, `api/app.py`, `api/export.py` | Built; tested with hostile tags and statements |
| Another site in the reviewer's browser approving findings (CSRF, DNS rebinding) | Loopback Host names only; a change needs a JSON body and, if an Origin is sent, a loopback one; no CORS | `api/app.py` | Built; tested |
| Review API reachable from other machines | Binds to 127.0.0.1, with no option to change it | `api/__main__.py` | Built |
| A review changed or a finding edited afterwards | One write-once decision file per finding; finding files are never edited; approval needs every cited record to resolve | `api/decisions.py`, `api/app.py` | Built; tested |
| Runaway cost | Account-wide AWS Budget emails at USD 5, 10 and 20 actual and a forecast over 20 (alerts, not a stop); no schedule unless switched on; queue concurrency capped at 2; no public endpoints | `infra/terraform/` | Budget alert deployed (bootstrap); the rest built and tested in AWS |
| Runaway LLM cost | Per run: at most 20 calls, 16,000 input and 2,048 output tokens per call, 60,000 tokens in total, checked before each call; no schedule calls the model | `agent/graph/budget.py` | Built |
| Feed data sent outside Australia | Bedrock AU profile only; the global profile is not used | `agent/providers.py` | Built; every recorded Bedrock run used the AU profile |
| Feed data sent to a tracing service | LangGraph's LangSmith tracing stays off; it starts only if `LANGSMITH_TRACING` is set | runbook | Documented |
| Auto-publication or auto-blocking | Every finding is queued as `pending`. Only a person's approval in the review app changes that, once. Export holds approved findings only, and nothing blocks anything | `agent/graph/`, `api/` | Built |
| Leaked AWS credentials | No secrets in the repo. CI uses short-lived OIDC sessions, trusted only for this repository's `aws` environment. The budget email lives in git-ignored tfvars | `.github/workflows/`, bootstrap | Deployed (bootstrap) |
| Leaked abuse.ch Auth-Key | Kept in Secrets Manager, never in code or logs | infra | Planned |
