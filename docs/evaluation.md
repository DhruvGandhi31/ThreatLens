# Evaluation

Every figure here comes from a recorded run, with its command and date. Results on synthetic data
are labelled synthetic.

## Test suite (acceptance: curated edge-case suite passes)

- **Run:** 2026-12-20, `uv run pytest` (equivalently `python -m uv run pytest`), Python 3.12.16,
  pytest 9.2.0, Windows 11.
- **Result:** 250 passed, 0 failed (synthetic inputs). An earlier merge to `main` ran the suite as
  it was then (163 tests), lint and `terraform validate` on GitHub Actions, and all passed. The
  agent tests have not run in CI yet.

| File | Tests | Covers |
|---|---|---|
| `tests/test_normalise_url.py` | 42 | URL canonical forms and rejections |
| `tests/test_normalise_domain.py` | 28 | Domain canonical forms (IDN, case, defang) and rejections |
| `tests/test_normalise_ip.py` | 22 | IPv4/IPv6, ports, mapped addresses, rejections |
| `tests/test_normalise_hash.py` | 15 | MD5/SHA-1/SHA-256 forms and rejections |
| `tests/test_adapters.py` | 25 | Both adapters against fixtures, envelopes, malformed entries |
| `tests/test_fixtures.py` | 3 | Fixtures are synthetic, use reserved space, and are tamper-evident |
| `tests/test_ingest.py` | 14 | Snapshot keys, message validation, ingest to S3 and queue, retries, fixture-only mode, the schedule's input |
| `tests/test_deduplicate.py` | 9 | Stable IDs, first and last seen under repeats and out-of-order snapshots, multi-source indicators |
| `tests/test_pipeline.py` | 5 | End to end on fixtures, redelivery, per-message failure, no feed text in logs |
| `tests/test_build_lambda.py` | 3 | Package bytes do not depend on the build OS (line endings, launcher `RECORD` lines) |
| `tests/test_correlate.py` | 6 | Grouping by exact host or file, order and repeat independence, the finding's indicator |
| `tests/test_agent_schemas.py` | 26 | Draft schema (extra fields, enums, lengths, hidden characters), evidence checks, fixed ID patterns, the tool schema matching the model |
| `tests/test_baseline.py` | 11 | Template categories, confidence, wording, no free feed text copied (including the planted injection tag) |
| `tests/test_agent_tools.py` | 12 | Investigation window, both evidence readers (the DynamoDB one reads back what the pipeline wrote), the tool allowlist |
| `tests/test_providers.py` | 15 | Bedrock and Ollama request shapes, replies, refusals and errors, all against fakes |
| `tests/test_agent_graph.py` | 14 | The fixed graph, baseline and model runs, every fallback path, prompt separation, the budget limits, the write-once queue, the command line |

Every test runs with network access blocked (`tests/conftest.py`). AWS calls go to in-memory
stand-ins (`tests/fakes.py`), and model calls to scripted replies (`tests/agent_support.py`), so
no test calls Bedrock or Ollama. They reject any request shape the code does not use, but they are not
DynamoDB itself. The smoke test below checked the conditional writes against the real table.

## Pipeline on the sample feeds (synthetic)

- **Run:** 2026-12-20, `uv run pytest tests/test_pipeline.py`. Values are asserted in
  `test_fixtures_become_deduplicated_evidence` and `test_reprocessing_and_newer_snapshots_add_no_duplicates`.
- **Result:** 19 feed entries gave 14 pieces of evidence about 13 indicators (one URL is in both
  feeds), and 5 entries were rejected with reason codes. Processing the same snapshots again, and a
  next-day snapshot, added 0 new evidence. First seen stayed on day 1, and last seen moved to day 2.

## Report job on the sample feeds (synthetic, no model)

- **Run 1:** 2026-12-20 15:20 UTC, `uv run python -m agent.run --day 2026-12-20` (fixtures,
  template only, queue in a scratch folder).
- **Run 2:** 2026-12-20 15:30 UTC,
  `uv run python -m agent.run --day 2026-12-19 --evidence dynamodb` against the deployed table
  (read-only), for the smoke-test day.

| Run | Evidence | Groups | Queued | By template | Model calls |
|---|---|---|---|---|---|
| 1, fixtures | 14 | 11 | 11 | 11 | 0 |
| 2, DynamoDB | 14 | 11 | 11 | 11 | 0 |

- The two runs cited the same 14 evidence IDs and gave the same indicator, category and confidence
  for every group. So the DynamoDB reader returns what the pipeline stored.
- Groups with both sources (`dl.payload-host.example`, `198.51.100.23`) came out `medium`, and all
  others `low`. Categories: 6 `malware_distribution`, 3 `command_and_control`, 2
  `malware_sample`.
- The same command for 2026-12-20 on DynamoDB found 0 evidence: nothing had been collected that day
  yet.
- These are template results on synthetic data. They are not a classification result.

## AWS deployment (synthetic data)

- **Deployed:** 2026-12-20 from the owner's machine, Terraform 1.16.5, AWS provider 6.75.0,
  `ap-southeast-2`. Bootstrap added 10 resources and the app stack 20. Two later applies changed
  the budget alerts (1 changed) and fixed the schedule input (2 changed).
- **Smoke test:** 2026-12-20, 06:33–06:37 Sydney time (2026-12-19 19:33–19:37 UTC). The ingest
  function was invoked by hand twice for each feed
  (`aws lambda invoke --function-name threatlens-ingest --payload '{"source":"urlhaus"}'`), then
  the normalise log lines were read and the table counted
  (`aws dynamodb scan --table-name threatlens-evidence --select COUNT`).

| Run | Feed | Entries | New evidence | Repeated | Rejected |
|---|---|---|---|---|---|
| 1 | URLhaus | 8 | 6 | 0 | 2 |
| 1 | ThreatFox | 11 | 8 | 0 | 3 |
| 2 | URLhaus | 8 | 0 | 6 | 2 |
| 2 | ThreatFox | 11 | 0 | 8 | 3 |

- The table held 27 items after both runs (13 indicators and 14 pieces of evidence), the same as the
  local run. Every piece of evidence kept its run 1 first-seen time, and its last-seen time moved
  to run 2. Both queues were empty afterwards, including the dead-letter queue.
- Lambda `REPORT` lines, cold starts, one run each (not a latency benchmark): normalise took
  2,309.55 ms and 1,833.99 ms, with a peak of 129 MB of its 256 MB. Ingest took 1,427.53 ms.
- **Found and fixed:** the schedules ran as soon as they were created, and both runs failed (6
  failures including Lambda's two automatic retries each; nothing was written). Terraform's
  `jsonencode` had written `<aws.scheduler.scheduled-time>` as `\u003c...\u003e`, so Scheduler
  passed the placeholder text instead of the time. The input is now a plain string, AWS stores it
  unescaped (checked with `aws scheduler get-schedule`), and
  `test_the_schedule_input_keeps_the_scheduler_placeholder_literal` guards it.
- **GitHub Actions deploy:** the first run (2026-12-19, 21:45 UTC) failed at sign-in with
  `Not authorized to perform sts:AssumeRoleWithWebIdentity`. GitHub now puts the owner and
  repository IDs in the OIDC subject, and the role expected the older form; CloudTrail showed the
  subject sent. After the trust policy fix (1 changed), the run on 2026-12-20 succeeded and updated
  both functions at 14:10 UTC.
- **Found and fixed:** that run uploaded a package whose bytes differed from the Windows build.
  Comparing the two zips entry by entry showed 11 source files and the fixtures README with CRLF
  line endings on Windows, and one `RECORD` line naming a launcher that differs by OS (`bin/idna`
  or `bin/idna.exe`). `infra/build_lambda.py` now stores our text files with LF and drops those
  lines. Afterwards the Windows build differed from the deployed Linux build only by that dropped
  line.

## Not yet run

There are no figures yet for these:

- Any run with a real model. A Bedrock run costs money and waits for the owner's approval; an
  Ollama run needs a model pulled first.
- Classification (macro-F1, per-class precision and recall against the baseline)
- Evidence resolution and the human-checked claim sample
- Security fixtures (unauthorised tool calls, disclosures)
- Cost per finding and p50/p95 latency (the run summary records tokens and latency per call)
- Measured AWS cost of the pipeline, including idle queue polling (waiting for billing data)
- A scheduled run after the schedule fix. At 15:29 UTC on 2026-12-20 none had run yet: Scheduler's
  `InvocationAttemptCount` showed only the two failed attempts at creation on 2026-12-19.
- The dead-letter queue receiving a real failure in AWS
- A CI build matching a Windows build byte for byte: after the next deploy from GitHub Actions, a
  local `terraform plan` should show no changes
