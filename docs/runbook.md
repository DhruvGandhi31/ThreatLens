# Runbook

Everything built so far runs locally. Operational steps for AWS will be added with the cloud
components.

## Local checks

```sh
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

## Parse a fixture by hand

```sh
uv run python -c "from ingestion.adapters import ADAPTERS; from ingestion.fixtures import load_manifest, load_snapshot; e = load_manifest().fixtures[0]; r = ADAPTERS[e.source].parse(load_snapshot(e)); print(len(r.records), 'records,', [x.reason for x in r.rejections])"
```

## Change or add a fixture

1. Edit or add the JSON response body in `datasets/fixtures/`. Use only reserved names and addresses
   (see `datasets/fixtures/README.md`).
2. Compute its SHA-256 (`sha256sum <file>`) and update `manifest.json`. A mismatched hash makes
   loading fail.
3. Run the tests. `tests/test_fixtures.py` fails if any indicator falls outside reserved space.

## Enabling live ingestion (not yet)

Live ingestion stays off until the owner confirms an abuse.ch Auth-Key and a not-for-profit use.
Before switching it on, check the items under "To verify before live ingestion" in
`docs/architecture.md`.
