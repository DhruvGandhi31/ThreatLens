# Architecture

## Target (from the spec)

EventBridge Scheduler -> ingest Lambda -> S3 raw snapshot + SQS (with DLQ) -> normalise Lambda ->
DynamoDB evidence index -> report job (batched per investigation window, stable job ID) -> agent ->
schema + evidence validator -> review queue -> approved export. Terraform for all infrastructure.

## What is built so far

Everything up to the evidence index. The AWS part is written and planned with Terraform but not
deployed yet. Nothing here touches a listed indicator.

```
EventBridge Scheduler (daily, one schedule per source, passes its scheduled time)
   |
   v
ingest Lambda                      ingestion/handler.py
   |  fixture bytes, unchanged -> S3  raw/<source>/<yyyy>/<mm>/<dd>/<source>-<run time>.json
   |  SnapshotMessage(source, key, retrieved_at, sha256, synthetic) -> SQS
   v
SQS queue (3 receives, then dead-letter queue)
   |
   v
normalise Lambda                   pipeline/handler.py
   |  S3 bytes, SHA-256 checked against the message
   |  adapter.parse()               ingestion/adapters/
   |  normalise()                   pipeline/normalise/
   |  build_evidence() + upsert     pipeline/deduplicate/
   v
DynamoDB evidence index (threatlens-evidence)
```

### Adapter contract (`ingestion/adapters/base.py`)

- Input: a `Snapshot`, the raw response body plus the time it was retrieved. Adapters do not
  fetch; with live ingestion off, snapshots come from `datasets/fixtures/`.
- Output: `ParseResult`, made of `SourceRecord`s and `Rejection`s.
- Each `SourceRecord` carries its provenance:
  - `source` and `source_record_id`
  - `observed_at`: the feed's `date_added` or `first_seen`
  - `retrieved_at`
  - `content_hash`: SHA-256 of the entry as canonical JSON
  - the declared `indicator_type`
  - `raw_value`, untouched
  - typed context: threat type, malware, status, confidence, reporter, tags
- Feed entries are validated with Pydantic models. Unknown fields are ignored, and string fields
  are length-capped.
- A bad entry becomes a `Rejection` with a fixed reason code and never stops the batch. Codes never
  contain feed text.
- An unusable snapshot raises `FeedError`: not JSON, wrong envelope, or a `query_status` other than
  `ok` or `no_results`.
- ThreatFox `ioc_type` mapping: `url`, `domain`, `ip:port`, `md5_hash`, `sha1_hash`, `sha256_hash`.
  Any other type is rejected.

### Normalisation rules (`pipeline/normalise/`)

Every type first gets the same preparation:
- Trim surrounding whitespace.
- Reject empty or over-long input (4096 characters max).
- Reject any whitespace, control character, Unicode format character (bidi overrides, zero-width)
  or surrogate.
- Undo common defanging: `hxxp`, `[.]`, `(.)`, `[dot]`, `[:]`, `[://]`.

| Type | Canonical form | Notable rejections |
|---|---|---|
| Domain | Lower case, A-label (punycode via IDNA 2008 / UTS 46), no trailing dot, underscores allowed | IP literal, single label, empty or invalid label, numeric TLD, over 253 characters, invalid IDN |
| IP | `ipaddress` canonical text; IPv4-mapped IPv6 becomes IPv4; optional port from `a.b.c.d:p` or `[v6]:p` | Leading-zero, integer, hex or short IPv4 forms; scoped IPv6 (`%zone`); port outside 1-65535 |
| URL | Lower-case scheme and host, host normalised as above, default port dropped, empty path becomes `/`, percent-escapes upper-cased with unreserved ones decoded, other unsafe characters percent-encoded (UTF-8), fragment dropped, query order kept | Missing scheme or host, backslash anywhere (browsers and urllib disagree on it), unbracketed IPv6, bad port |
| Hash | Lower-case hex of the declared length (MD5 32, SHA-1 40, SHA-256 64) | Non-hex, wrong length for the declared type, digest of zero bytes |

The URL host is exposed as `host` so URL indicators can be correlated with domain and IP indicators
once correlation is added.

### Dedupe and provenance (`pipeline/deduplicate/`)

- `indicator_id` = `ind_` + the first 24 hex characters of SHA-256 over the normalised type and
  value. The same indicator gets the same ID from any source or snapshot.
- `evidence_id` = `ev_` + the first 24 hex characters of SHA-256 over source, source record ID and
  content hash. The same feed record read again in a later snapshot keeps its ID. If the record's
  content changes, it becomes new evidence and the old version is kept.
- Table layout (partition `pk`, sort `sk`):
  - `pk=<indicator_id>, sk=META`: type, value, host, and the set of sources listing it.
  - `pk=<indicator_id>, sk=EV#<evidence_id>`: the record's provenance (source, record ID, content
    hash, raw value, observed time, context fields, synthetic flag), plus first and last retrieval
    time and snapshot key.
- Every write is an `UpdateItem` upsert. First and last retrieval are set under conditions
  (`attribute_not_exists OR stored > new`, and `stored < new`). So redelivered messages, retried
  runs and snapshots processed out of order give the same final state as one in-order pass.
- Times are stored as fixed-width UTC text, so text order is time order.

### AWS pipeline (`infra/terraform/`)

- **Idempotent at every step.** The snapshot key is derived from the scheduled time, so a retried
  run overwrites its own object. Queue redelivery is harmless because evidence writes are upserts.
- **Messages name a key, never a bucket.** The key must match the raw layout pattern. The bucket
  comes from configuration, and the stored bytes must match the SHA-256 in the message. Snapshots
  over 16 MiB are refused.
- **Failures are per message.** Batch size is 1, and the function reports partial batch failures.
  After 3 receives, a message moves to the dead-letter queue, which keeps it for 14 days.
- **Logs carry counts and fixed codes only.** A test checks that no fixture text reaches the logs.
- **One role per function**, each limited to its own actions on its own resources. Every app role
  also carries the `threatlens-app-boundary` permissions boundary from the bootstrap stack.

## Decisions

Settled with the owner on 2026-12-20 (the spec's open decisions):

1. **LLM provider.** Amazon Bedrock, Claude Sonnet 5.5 via the AU geo inference profile
   (`au.anthropic.claude-sonnet-5-5`; routes only between Sydney and Melbourne), for the deployed
   pipeline and the recorded eval. Ollama on the developer machine for local development. Both sit
   behind one thin provider interface (not built yet).
   - Why: no Claude model runs in-Region in ap-southeast-2; the AU profile keeps data in Australia.
   - Price (AWS Price List API, ap-southeast-2, published 2026-12-18): USD 2.20 per 1M input tokens
     and USD 11.00 per 1M output tokens.
   - Ollama is not named in the spec; this is a recorded deviation. It cannot serve the deployed
     pipeline.
2. **abuse.ch access.** Synthetic fixtures only for now. Live ingestion stays off until the owner
   confirms an Auth-Key and a not-for-profit use.
3. **Agent graph.** LangGraph with a small explicit graph and fixed edges, with no autonomous loop
   (not built yet).
4. **Tooling.** uv-managed Python 3.12 (matches the Lambda runtime); a separate git repo per project.

Choices made while building ingestion and normalisation (the simplest option consistent with the
spec):

- **Synthetic fixtures** shaped like the documented responses, using only reserved names, addresses
  and labelled hashes. Reason: the abuse.ch terms give no redistribution licence for URLhaus or
  ThreatFox data.
- **Fixture format:** the raw response body as a file, with `manifest.json` pinning SHA-256 and
  retrieval time. The adapter parses the exact bytes, and drift is detected.
- **`IndicatorType` lives in the adapter contract.** Adapters declare it and the pipeline consumes it.
- **`idna` dependency** for IDNA 2008. The stdlib codec implements IDNA 2003, which folds `ß` to `ss`.

Choices made while building the AWS pipeline:

- **Region `ap-southeast-2`.** The AU Bedrock profile chosen for the agent can only be called from
  Australian regions.
- **Two Terraform stacks.** `bootstrap` (local state, applied once by the owner) holds what the
  deploy itself depends on: the state bucket, the GitHub OIDC provider, the deploy role, the
  permissions boundary and the budget alert. The app stack keeps its state in that bucket, with S3
  native locking (no lock table).
- **The CI role is fenced in.** It can manage only `threatlens-*` resources, and it can create or
  change a role only if that role carries the boundary. Without that, a deploy role able to create
  roles could grant itself more.
- **The deploy role trusts GitHub's immutable subject,**
  `repo:OWNER@OWNER-ID/REPO@REPO-ID:environment:aws`, which repositories created after 2026-07-15
  get by default ([GitHub changelog](https://github.blog/changelog/2026-04-23-immutable-subject-claims-for-GitHub-actions-oidc-tokens/)).
  The numeric IDs stop a re-created repository with the same name from matching. The first deploy
  run failed because the role expected the older `repo:OWNER/REPO:...` form.
- **Deploys are manual.** The `deploy` workflow runs only when started by hand on `main`, in the
  `aws` environment that the role trusts. Merging alone never changes AWS.
- **One package for both functions.** It targets Arm (Graviton), and `infra/build_lambda.py` builds it
  reproducibly, with the same bytes on Windows and on GitHub's Linux runners. Runtime dependencies
  come from `uv.lock` with hash checking. boto3 comes from the Lambda runtime.
- **Account-wide budget.** USD 20 a month, with emails at USD 5, 10 and 20 of actual spend and when
  the forecast passes 20. It has no filter, so it also reports spending outside ThreatLens.
- **Schedule input is a plain JSON string.** Terraform's `jsonencode` escapes `<` and `>`, and
  Scheduler replaces `<aws.scheduler.scheduled-time>` only when it appears literally. The first
  deploy hit this; a test now checks the string.
- **Daily schedule; batch size 1; queue concurrency capped at 2** (the minimum). Fixture snapshots
  are small, so these favour low cost and simple failure handling over throughput.
- **Fixture mode only.** `SOURCE_MODE` accepts only `fixtures`. The ingest function has no network
  code path to a feed.
- **No snapshot expiry.** Raw snapshots back the provenance trail and are a few KB each. Revisit when
  live ingestion is on.

## To verify before live ingestion

- ThreatFox hash `ioc_type` names (`md5_hash`, `sha1_hash`, `sha256_hash`). The documentation's type
  list was truncated when read; check against the live `types` query.
- Whether URLhaus `tags` can be `null`. Both `null` and lists are handled.
- The real error response for a missing or invalid Auth-Key. Any status other than `ok` or
  `no_results` raises `FeedError`.
