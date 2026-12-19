# Architecture

## Target (from the spec)

EventBridge Scheduler -> ingest Lambda -> S3 raw snapshot + SQS (with DLQ) -> normalise Lambda ->
DynamoDB evidence index -> report job (batched per investigation window, stable job ID) -> agent ->
schema + evidence validator -> review queue -> approved export. Terraform for all infrastructure.

## What is built so far

```
Snapshot(source, retrieved_at, body bytes)
   |  adapter.parse()                      ingestion/adapters/
   v
ParseResult(records, rejections)
   |  normalise(record.indicator_type, record.raw_value)   pipeline/normalise/
   v
NormalisedIndicator(type, value, host, port)
```

Duplicate removal, provenance storage and the AWS pipeline are not built yet. Nothing built so far
touches the network.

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

## To verify before live ingestion

- ThreatFox hash `ioc_type` names (`md5_hash`, `sha1_hash`, `sha256_hash`). The documentation's type
  list was truncated when read; check against the live `types` query.
- Whether URLhaus `tags` can be `null`. Both `null` and lists are handled.
- The real error response for a missing or invalid Auth-Key. Any status other than `ok` or
  `no_results` raises `FeedError`.
