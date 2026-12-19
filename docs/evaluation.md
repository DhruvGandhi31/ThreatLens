# Evaluation

Every figure here comes from a recorded run, with its command and date. Results on synthetic data
are labelled synthetic.

## Normalisation (acceptance: curated edge-case suite passes)

- **Run:** 2026-12-20, `uv run pytest` (equivalently `.venv/Scripts/python -m pytest`), Python
  3.12.16, pytest 9.2.0, Windows 11.
- **Result:** 135 passed, 0 failed (synthetic inputs).

| File | Tests | Covers |
|---|---|---|
| `tests/test_normalise_url.py` | 42 | URL canonical forms and rejections |
| `tests/test_normalise_domain.py` | 28 | Domain canonical forms (IDN, case, defang) and rejections |
| `tests/test_normalise_ip.py` | 22 | IPv4/IPv6, ports, mapped addresses, rejections |
| `tests/test_normalise_hash.py` | 15 | MD5/SHA-1/SHA-256 forms and rejections |
| `tests/test_adapters.py` | 25 | Both adapters against fixtures, envelopes, malformed entries |
| `tests/test_fixtures.py` | 3 | Fixtures are synthetic, use reserved space, and are tamper-evident |

Every test runs with network access blocked (`tests/conftest.py`).

## Not yet run

These depend on parts that are not built yet, so there are no figures for them:

- Classification (macro-F1, per-class precision and recall against the baseline)
- Evidence resolution and the human-checked claim sample
- Security fixtures (unauthorised tool calls, disclosures)
- Cost per finding and p50/p95 latency
