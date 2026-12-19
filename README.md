# ThreatLens

Evidence-grounded threat intel pipeline (portfolio MVP). It collects public threat indicators,
normalises them with provenance, and has a bounded agent draft a reviewable finding per indicator
group. A human approves before anything counts as published. Observed facts and inferences are kept
apart, and a feed listing is never treated as proof that a host or person is malicious.

The full scope is in [SPEC.md](SPEC.md). Working rules for Claude Code are in [CLAUDE.md](CLAUDE.md).

## Status

| Milestone | State |
|---|---|
| 1. Adapters + fixtures | Built on branch `m1-adapters-fixtures`, awaiting commit |
| 2. Pipeline on AWS | Not started |
| 3. Agent | Not started |
| 4. Review + eval (ship line) | Not started |

What works now (local only, no network, no AWS):

- Source adapters for URLhaus (`/v1/urls/recent/`) and ThreatFox (`get_iocs`) behind one interface.
  They parse a stored response body into typed records with provenance and reject bad entries one by
  one, with fixed reason codes.
- Normalisation of URLs, domains, IP addresses and MD5/SHA-1/SHA-256 hashes to canonical text. It
  never fetches, resolves or connects to anything; the test suite blocks sockets to prove it.
- Synthetic, byte-frozen fixtures (see [datasets/fixtures/README.md](datasets/fixtures/README.md)).

## Layout

```
ingestion/adapters/   adapter contract (base.py), urlhaus.py, threatfox.py
ingestion/fixtures.py loads frozen fixtures as snapshots, verifying pinned SHA-256
pipeline/normalise/   url, domain, IP and hash normalisation
datasets/fixtures/    synthetic fixtures + manifest.json
tests/                pytest suite (network blocked for every test)
docs/                 architecture, threat model, evaluation, runbook
```

Folders for later milestones (`pipeline/deduplicate`, `pipeline/correlate`, `agent/`, `api/`, `web/`,
`evals/`, `infra/terraform/`) are created when their milestone starts.

## Setup

Requires [uv](https://docs.astral.sh/uv/). It installs Python 3.12 and the locked dependencies.

```sh
python -m pip install --user uv   # once, if uv is not installed
uv sync                           # .venv with Python 3.12 + locked dependencies
uv run pytest                     # test suite
uv run ruff check .               # lint
uv run ruff format --check .      # formatting
```

If the `uv` command is not on your PATH after a `--user` install, use `python -m uv` instead.

## Data and licensing

URLhaus and ThreatFox need a free abuse.ch Auth-Key. Their terms (<https://abuse.ch/terms-of-use/>)
allow free use only for not-for-profit purposes and grant no open licence for these feeds. So this
repo commits **synthetic fixtures only**. Live ingestion is off until the owner confirms access and a
not-for-profit use. Real snapshots would live in S3 or the git-ignored `datasets/snapshots/`.

## Decisions

The spec's open decisions were settled on 2026-12-20; see
[docs/architecture.md](docs/architecture.md#decisions). In short: Bedrock Sonnet 5.5 (AU profile) for
the deployed pipeline and recorded eval, Ollama for local development, synthetic fixtures until live
access is confirmed, and LangGraph with fixed edges.

## AWS resources and teardown

Milestone 1 creates no AWS resources, so there is nothing to tear down yet. Teardown steps arrive
with Milestone 2.
