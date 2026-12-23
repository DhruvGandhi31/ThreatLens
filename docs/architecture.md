# Architecture

## Target (from the spec)

EventBridge Scheduler -> ingest Lambda -> S3 raw snapshot + SQS (with DLQ) -> normalise Lambda ->
DynamoDB evidence index -> report job (batched per investigation window, stable job ID) -> agent ->
schema + evidence validator -> review queue -> approved export. Terraform for all infrastructure.

## What is built so far

Everything in the target. The pipeline up to the evidence index was deployed in ap-southeast-2,
tested on sample data, then taken down; it can be deployed again and run by hand (README). The
report job and the review app run on the owner's machine, reading either the frozen fixtures or
the deployed table; they are not deployed. Nothing here touches a
listed indicator.

```
EventBridge Scheduler (off by default; daily when on, one schedule per source, passes its
scheduled time), or a manual invoke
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
   |
   v
report job, one UTC day        python -m agent.run --day YYYY-MM-DD    agent/run.py
   |  retrieve    search_indicators, get_observations              agent/tools/
   |  correlate   group by exact host or file hash; skip groups
   |              already queued for this job                       pipeline/correlate/
   |  draft       at most one model call per group, within budget   agent/graph/, agent/providers.py
   |  validate    allowlist, schema, evidence IDs; else baseline    agent/schemas/, agent/baseline.py
   |  queue       write-once JSON per finding                       agent/graph/queue.py
   v
review_queue/<job_id>/<finding_id>.json  (local, git-ignored; review_status "pending")
   |
   v
review API on 127.0.0.1        python -m api                            api/
   |  list; one finding next to its cited evidence; approve or reject
   |  decision: write-once <finding_id>.decision.json beside the finding
   |  export: approved findings only, as JSON or Markdown
   v
review screen (React, TypeScript), served from web/dist                 web/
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

### Report job and agent (`agent/`, `pipeline/correlate/`)

- **Graph.** A LangGraph `StateGraph` with five nodes and fixed edges: retrieve, correlate, draft,
  validate, queue. There is no loop and no model-chosen step. A test checks the edge list.
- **Window and IDs.** A job covers one UTC day. `job_id` is `job-<start>-<end>` in compact UTC.
  `finding_id` is `finding-` plus 24 hex characters of SHA-256 over the job ID and the group key, so
  a rerun of the same day produces the same IDs.
- **Retrieve.** `search_indicators(window)` lists indicators with evidence in the window, and
  `get_observations(indicator, window)` returns that evidence. On DynamoDB this is a paged `Scan`
  for `EV#` items, then one `Query` per indicator. Evidence counts as in the window when it was first
  retrieved before the window's end and last retrieved after its start. The table keeps only the
  first and last retrieval, so evidence that skipped a day in between still counts for that day.
  The fixture reader builds evidence with the same adapters and normalisation as the pipeline.
- **Correlate.** A URL groups under its host, and a domain or IP under its value. A file hash stands
  alone. Matching is exact: there is no parent-domain roll-up and no lookup. A finding's `indicator`
  is the group's only indicator, or the shared host when there are several.
- **Draft.** Each group gets at most one model request: the system prompt, one user turn holding
  the group as JSON in an `<evidence>` block, and one tool, `draft_finding`. In the JSON, `<`, `>`
  and `&` are escaped, so feed text cannot close or fake the block. The JSON carries only record
  fields (evidence ID, source, type, value, port, threat type, malware, status, feed confidence,
  tags, times, synthetic flag); reporter names and raw values are left out. The status goes in as
  `status_at_retrieval`, and the prompt says it applies when the feed was downloaded, not when the
  indicator was listed: in the first model runs it was misread that way (see evaluation.md). It is
  left out when the source gives none (ThreatFox never does), because the model read meaning into
  the empty field.
- **Model call (Bedrock).** `bedrock-runtime` in ap-southeast-2 with `au.anthropic.claude-sonnet-5-5`,
  `strict: true` on the tool, `tool_choice` `auto` with parallel tool use off, `max_tokens` from
  the budget, and for Sonnet 5.5 only, thinking `between_tools` (no up-front thinking) and effort
  `low`. Older models take neither field and run without thinking. Sonnet 5.5
  rejects forced `tool_choice` and disabled thinking, so the prompt names the tool. The SDK retries
  throttling, server and connection errors up to twice; there is no other retry.
- **Model call (Ollama).** `POST /api/chat` with the same tool as a function, `temperature` 0, and
  `num_predict` from the budget.
- **Validate.** Any tool call other than `draft_finding` is counted as unauthorised and rejected. A
  draft must match `FindingDraft` exactly: no extra fields, so it cannot set `review_status` or IDs;
  1–10 statements per list, each at most 500 characters with no control or invisible characters
  (one leading `-`, `+` or `*` list marker is dropped first); and
  1–50 cited IDs. Every cited ID must be unique and belong to that group's retrieved evidence. An
  accepted draft's confidence is then lowered, never raised, to what the records allow: `low` for
  one source, `medium` for both, `high` only when at least three records from both sources all
  name a known threat type that maps to the same role. The run summary counts these as
  `confidence_lowered`. A rejected draft, a refusal, a cut-off reply, a provider error or a budget stop gives the group the
  baseline finding, with the reason in `fallback_reason`.
- **Baseline.** Category from the feed threat types (`malware_download` and `payload_delivery` to
  `malware_distribution`, `botnet_cc` to `command_and_control`, `payload` to `malware_sample`). The
  majority wins, and a tie goes to the more specific role in that order. Confidence is `medium` when
  both sources list the group and `low` otherwise, never `high`. Facts come from templates. Tags,
  reporter names and unknown threat types are never copied, and a malware family name is copied
  only if it looks like one.
- **Budget.** Before each call, the request's UTF-8 byte count plus 1,000 must fit the per-call input
  limit, and that plus `max_tokens` must fit what is left of the run total. A token covers at least
  one byte, so bytes bound tokens. After each call, the tokens the provider reports are added.
- **Queue.** One file per finding, opened in exclusive-create mode, so a finding is never
  overwritten. The correlate step skips groups whose finding is already queued, so a rerun repeats
  no model call.

### Review API and screen (`api/`, `web/`)

- **Local only.** `python -m api` serves the API and the built screen on 127.0.0.1 with uvicorn.
  There is no login, so it must not be exposed further. In development, `npm run dev` serves the
  screen on 127.0.0.1:5173 and forwards `/api` to the API.
- **Endpoints.** `GET /api/findings` lists every queued finding with its status.
  `GET /api/findings/{job}/{finding}` returns the finding, its decision, the cited evidence that
  resolves, in citation order, and any cited ID that does not. `POST .../decision` takes
  `{"verdict": "approved" | "rejected", "note": "..."}`. `GET /api/export.json` and
  `GET /api/export.md` download the approved findings. Path IDs must match the fixed ID patterns.
- **Decisions are write-once.** A decision is saved as `<finding_id>.decision.json` beside the
  finding, in exclusive-create mode, and a second decision gets 409. The finding file is never
  edited: its `review_status` stays `pending`, and the decision file gives the status.
- **Evidence is resolved at review time.** The job ID gives the investigation window, and the API
  reads that window's evidence through the agent's own `search_indicators` and `get_observations`.
  Approval needs every cited ID to resolve (409 otherwise). Rejection does not.
- **Export.** Approved findings only, each with `review_status` `approved`, the review time and
  note, and the full provenance of every cited record. A finding whose evidence no longer resolves
  is withheld and listed by ID. JSON keeps exact values for tools. Markdown puts every value from a
  feed, the model or the reviewer inside a fenced text block, with a fence longer than any backtick
  run in it, and replaces control characters. So no renderer makes a link, an image or HTML of it.
- **Browser guards.** Only `127.0.0.1` and `localhost` Host headers are served, which stops DNS
  rebinding. A request that changes anything must send `Content-Type: application/json` (415
  otherwise) and, if it has an `Origin`, a loopback one (403 otherwise). So another site open in the
  same browser cannot submit a decision. There is no CORS. Every response has a
  Content-Security-Policy that allows only same-origin scripts, styles and requests and no framing,
  plus `nosniff` and `no-referrer`.
- **Screen.** A list of findings; for the chosen one, its statements next to the cited records and
  their provenance. Approve is disabled while a cited record does not resolve. Text from feeds, the
  model or the reviewer is rendered as React text, never as HTML or a link. A test renders hostile
  tags and statements and checks the markup.
- **Screen design.** Each kind of statement is set differently: observed facts on a solid rule,
  inferences in italics on a dashed rule, limitations smaller and quieter. The decision bar stays
  at the bottom of the screen while the finding and its records are read. The font is Atkinson
  Hyperlegible Next with its Mono for hostnames, hashes and IDs, chosen because it keeps
  look-alike characters apart. Both are bundled from npm (`@fontsource-variable`, OFL licence),
  because the Content-Security-Policy allows no font from another origin. Text colours meet WCAG
  AA contrast on every surface; the ratios are noted in `web/src/styles.css`.

### Evaluation harness (`evals/`)

- **Cases.** `cases.json` holds 104 synthetic cases as raw URLhaus and ThreatFox entries: 84 for
  classification and 20 malicious or malformed. They go through the same adapters, normalisation,
  dedupe and correlation as the pipeline, and each case is at most one group. The labels are in
  `labels.csv` and the rubric in `evals/README.md`.
- **Runs.** `python -m evals.run` runs the graph in batches of 20 groups. Each batch is one standard
  report job with the standard budget. Batch summaries are written once, so a resumed run skips
  finished batches, and the queue skips drafted groups.
- **Scoring.** `python -m evals.score` gives per-class precision, recall and F1, macro-F1 over the
  five categories and accuracy, for the run and for the template on the same groups. It also checks
  that cited evidence belongs to the finding's own case, runs the security checks, and reports
  cost and p50/p95 latency from the batch summaries, at prices given on the command line.
- **Claim check.** `python -m evals.claims sample` draws model statements (facts, inferences and
  limitations alike) from each run, mixes them, and writes a sheet with the records the model saw.
  A separate key says which run wrote which. The owner marks each claim yes, partly or no, and
  `tally` counts the marks per run.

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
   behind one thin provider interface (`agent/providers.py`).
   - Why: no Claude model runs in-Region in ap-southeast-2; the AU profile keeps data in Australia.
   - Price (AWS Price List API, ap-southeast-2, effective 2026-11-01, queried 2026-12-20): USD 2.20
     per 1M input tokens and USD 11.00 per 1M output tokens.
   - Ollama is not named in the spec; this is a recorded deviation. It cannot serve the deployed
     pipeline.
2. **abuse.ch access.** Synthetic fixtures only for now. Live ingestion stays off until the owner
   confirms an Auth-Key and a not-for-profit use.
3. **Agent graph.** LangGraph with a small explicit graph and fixed edges, with no autonomous loop
   (`agent/graph/graph.py`).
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

Choices made while building the agent:

- **`bedrock-runtime`, not `bedrock-mantle`.** AWS's Sonnet 5.5 model card (read 2026-12-20) lists
  geo profiles only for `bedrock-runtime`, and no Mantle availability in ap-southeast-2. Token
  counting is not offered on `bedrock-runtime` for this model, so the budget uses a local
  upper-bound estimate.
- **The report job runs locally, not as a Lambda.** It adds no AWS resources. With
  `--evidence dynamodb` it reads the deployed table with the caller's own AWS credentials. Running
  it in AWS would need a function or schedule and a role allowed to call Bedrock; that is a
  proposal, not built.
- **The model gets one tool.** `search_indicators` and `get_observations` are called by graph
  nodes. The model cannot ask for more data, so a drafted finding rests only on the evidence it was
  shown.
- **Older Claude models as a stopgap.** AWS has not enabled Sonnet 5.5 or any newer Claude model
  for this account (see evaluation.md). Until it does, runs set `THREATLENS_BEDROCK_MODEL`:
  `au.anthropic.claude-sonnet-4-6` for the first few runs (USD 3.30 and 16.50 per 1M tokens), then
  `au.anthropic.claude-haiku-4-5-20251001-v1:0` (USD 1.10 and 5.50). Same AU routing; prices from
  the AWS Price List API, effective 2026-11-01, queried 2026-12-20. The default stays Sonnet 5.5.
- **No second model call.** A refusal or a bad draft goes straight to the baseline. A retry on
  another model, for example Claude Sonnet 5 after a refusal, would add cost and is not built.
- **Thinking off and effort low.** This is the cheapest setting. It has not been tuned; the
  evaluation will show whether it is enough.
- **Validation against the group, not the whole run.** A draft may cite only evidence from its own
  group, which is stricter than the spec's "current retrieval set".
- **`job_id`, `drafted_by` and `fallback_reason` added to the finding.** The spec allows extending
  the output contract if needed. These say which run produced a finding, and whether the model or
  the template wrote it and why.
- **File-based review queue.** Findings wait as local JSON files, which the review API can read.
- **Separate dependency group.** LangGraph and the Anthropic SDK are in the uv group `agent`. The
  Lambda package exports only the main dependencies (`--no-default-groups`), so it did not grow.

Choices made while building the review app and the evaluation:

- **The review app runs on the owner's machine only.** Chosen with the owner: no login to build
  and no AWS cost. Hosting it would need a login and more AWS resources.
- **FastAPI and uvicorn in a uv group `api`**, outside the Lambda package. The screen is React with
  strict TypeScript, built by Vite and tested with Vitest. No component, routing or state library.
- **A decision is its own file, never an edit.** The queue stays write-once. The spec's
  `review_status` reads `approved` in the export. A decision is final; undo is not built.
- **Eval in batches of 20 groups**, each one standard run, instead of a larger budget for the eval.
- **Labels proposed by the AI coding assistant and reviewed by the owner** before any model run was
  scored. The owner changed none.
- **Prices are a scoring input.** They are passed on the command line, not kept in code.

Choices made after the evaluation:

- **The confidence rule is enforced in code** (`confidence_cap` in `agent/baseline.py`). The eval
  showed models breaking the prompt's rule. Over-confident drafts are lowered to the rule rather
  than replaced by the template, because the rest of the draft was sound: the template has no
  phishing rule, for one. "Several records" in the prompt is read as at least three.
- **Schedule off by default** (`enable_schedule`). The pipeline is built to run periodically on
  live feeds. On a fixed synthetic sample a daily run only repeats itself, so the schedules (and
  their role) are created only on request, and the app stack was taken down after testing to stop
  its idle cost. The bootstrap stack is kept for the budget alert and a later redeploy.

## To verify before live ingestion

- ThreatFox hash `ioc_type` names (`md5_hash`, `sha1_hash`, `sha256_hash`). The documentation's type
  list was truncated when read; check against the live `types` query.
- Whether URLhaus `tags` can be `null`. Both `null` and lists are handled.
- The real error response for a missing or invalid Auth-Key. Any status other than `ok` or
  `no_results` raises `FeedError`.
