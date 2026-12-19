# Evaluation

Every figure here comes from a recorded run, with its command and date. Results on synthetic data
are labelled synthetic.

## Test suite (acceptance: curated edge-case suite passes)

- **Run:** 2026-12-20, `uv run pytest` (equivalently `python -m uv run pytest`), Python 3.12.16,
  pytest 9.2.0, Windows 11.
- **Result:** 162 passed, 0 failed (synthetic inputs).

| File | Tests | Covers |
|---|---|---|
| `tests/test_normalise_url.py` | 42 | URL canonical forms and rejections |
| `tests/test_normalise_domain.py` | 28 | Domain canonical forms (IDN, case, defang) and rejections |
| `tests/test_normalise_ip.py` | 22 | IPv4/IPv6, ports, mapped addresses, rejections |
| `tests/test_normalise_hash.py` | 15 | MD5/SHA-1/SHA-256 forms and rejections |
| `tests/test_adapters.py` | 25 | Both adapters against fixtures, envelopes, malformed entries |
| `tests/test_fixtures.py` | 3 | Fixtures are synthetic, use reserved space, and are tamper-evident |
| `tests/test_ingest.py` | 13 | Snapshot keys, message validation, ingest to S3 and queue, retries, fixture-only mode |
| `tests/test_deduplicate.py` | 9 | Stable IDs, first and last seen under repeats and out-of-order snapshots, multi-source indicators |
| `tests/test_pipeline.py` | 5 | End to end on fixtures, redelivery, per-message failure, no feed text in logs |

Every test runs with network access blocked (`tests/conftest.py`). AWS calls go to in-memory
stand-ins (`tests/fakes.py`). They reject any request shape the code does not use, but they are not
DynamoDB itself, so the conditional writes still need checking against the real table after
deployment.

## Pipeline on the sample feeds (synthetic)

- **Run:** 2026-12-20, `uv run pytest tests/test_pipeline.py`. Values are asserted in
  `test_fixtures_become_deduplicated_evidence` and `test_reprocessing_and_newer_snapshots_add_no_duplicates`.
- **Result:** 19 feed entries gave 14 pieces of evidence about 13 indicators (one URL is in both
  feeds), and 5 entries were rejected with reason codes. Processing the same snapshots again, and a
  next-day snapshot, added 0 new evidence. First seen stayed on day 1, and last seen moved to day 2.

## AWS deployment

Not deployed yet, so there are no cloud figures. `terraform plan` on 2026-12-20 (Terraform 1.16.5,
AWS provider 6.75.0) showed 10 resources to add for bootstrap and 20 for the app stack, with no
errors. The app stack was planned from a scratch copy with a local backend, because its state
bucket does not exist until bootstrap is applied.

## Not yet run

These depend on parts that are not built yet, so there are no figures for them:

- Classification (macro-F1, per-class precision and recall against the baseline)
- Evidence resolution and the human-checked claim sample
- Security fixtures (unauthorised tool calls, disclosures)
- Cost per finding and p50/p95 latency
- Measured AWS cost of the pipeline, including idle queue polling
