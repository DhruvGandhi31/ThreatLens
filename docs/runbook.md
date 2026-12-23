# Runbook

Local checks need uv, and Node.js 22 with npm for the review screen. The AWS steps need Terraform 1.10 or later, the AWS CLI, and credentials
for the target account. The AWS steps below were first run on 2026-12-20 from a Windows machine. The
GitHub Actions deploy first succeeded on the same day.

## Local checks

```sh
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
cd web && npm ci && npm test && npm run build   # type-checks, tests and builds the screen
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

## Draft findings (report job)

The report job drafts one finding per indicator group for one UTC day and writes them to
`review_queue/<job_id>/`, one JSON file each. It prints a run summary. Settings are listed in
`.env.example`.

```sh
uv run python -m agent.run --day 2026-12-20                                    # sample data, template only, free
uv run python -m agent.run --day 2026-12-19 --evidence dynamodb                # deployed table, read-only
uv run python -m agent.run --day 2026-12-20 --provider ollama                  # local model
uv run python -m agent.run --day 2026-12-20 --provider bedrock --max-calls 3   # Claude on Bedrock, paid
```

- **Reruns.** A rerun of the same day skips groups that already have a queued finding, so it never
  repeats a model call. To compare providers on the same day, give each run its own
  `--queue-dir`.
- **Reading the summary.** `drafted_by_model` and `drafted_by_baseline` count findings.
  `fallback_reasons` says why the template replaced a model draft:
  - `budget_calls`, `budget_call_input`, `budget_run_tokens`: a budget limit stopped the call
  - `api_status_<code>`, `api_unavailable`, `ollama_unavailable`: the provider failed
  - `refusal_<category>`: the model declined
  - `max_tokens`: the reply was cut off
  - `no_tool_call`, `several_tool_calls`, `unauthorised_tool`: the reply did not call
    `draft_finding` exactly once
  - `schema`, `duplicate_evidence`, `unknown_evidence`: the draft failed validation

  `unauthorised_tool_calls` counts calls to any other tool. `calls` lists tokens and latency for
  each model call.
- **Ollama.** Install Ollama, pull a model that supports tool calling (`ollama pull <model>`), and
  set `THREATLENS_OLLAMA_MODEL` to its name.
- **Bedrock.** Your AWS credentials need `bedrock:InvokeModel` on the AU inference profile
  (`arn:aws:bedrock:ap-southeast-2:<account-id>:inference-profile/au.anthropic.claude-sonnet-5-5`)
  and on `anthropic.claude-sonnet-5-5` in both `ap-southeast-2` and `ap-southeast-4`, where the
  profile routes requests. To use another model, set `THREATLENS_BEDROCK_MODEL`, for example
  `au.anthropic.claude-sonnet-4-6` or `au.anthropic.claude-haiku-4-5-20251001-v1:0` (stopgaps
  while Sonnet 5.5 is not enabled for the account). If the summary shows `api_status_403`, check model access in the Bedrock console
  and these permissions. Anthropic models also need a one-time use-case form and
  an accepted offer for the account; `aws bedrock get-foundation-model-availability --model-id
  anthropic.claude-sonnet-5-5` shows the agreement status. If the error says the model "is not
  available for this account", the block is on the account, and AWS Support has to lift it. Each run stays within the budget in the README; lower it
  further with `--max-calls`.
- **Tracing stays off.** LangGraph can send traces to LangSmith, an outside service, when
  `LANGSMITH_TRACING` is set. Leave it unset: traces would contain feed data.

## Review findings

The review app runs on your machine only. It has no login: never bind it to anything but
127.0.0.1 or put it behind a proxy.

```sh
uv run python -m agent.run --day 2026-12-20          # queue findings in review_queue/
cd web && npm ci && npm run build && cd ..           # once, and after changing the screen
uv run python -m api                                 # http://127.0.0.1:8000
uv run python -m api --evidence dynamodb             # evidence from the deployed table
```

- Pick a finding, read its statements next to the cited records, and approve or reject it, with an
  optional note. A decision is final. It is saved as `<finding_id>.decision.json` beside the
  finding, so deleting that file is the only way to undo one.
- Approve is disabled when a cited record is not in the evidence index for the finding's day; for
  example, the queue was written from the fixtures but the API reads DynamoDB. Start the API with
  the same `--evidence` as the report job.
- **Export** (links at the top, or `GET /api/export.json` and `/api/export.md`) holds approved
  findings only. A finding whose evidence no longer resolves is left out and listed as withheld.
- For screen development, run `npm run dev` in `web/` with the API running; it serves on
  http://127.0.0.1:5173 and forwards `/api` to port 8000.

## Run the evaluation

See `evals/README.md` for the case set and the labelling rubric.

```sh
uv run python -m evals.run --out evals/runs/template                 # template only, free
THREATLENS_BEDROCK_MODEL=au.anthropic.claude-haiku-4-5-20251001-v1:0 \
  uv run python -m evals.run --provider bedrock --out evals/runs/haiku-4-5 \
  --usd-per-mtok-in 1.10 --usd-per-mtok-out 5.50                       # paid
uv run python -m evals.score evals/runs/haiku-4-5 --usd-per-mtok-in 1.10 --usd-per-mtok-out 5.50
```

- A model run makes one call per group except the flood case: 100 calls in 6 batches. Each batch is
  capped like a report job (20 calls, 60,000 tokens), so the most a run can use is 6 times the
  per-run cap in the README.
- If a run stops part way, run the same command again: finished batches and drafted findings are
  skipped, so nothing is paid for twice. A different provider or model in the same folder is
  refused.
- Re-scoring after a label change needs no model call.
- `uv run python -m evals.claims sample --run <dir> --run <dir>` writes the claim sheet once;
  `uv run python -m evals.claims tally` counts the marks.

## Deploy to AWS

1. **Build the package** for both functions (Linux Arm, Python 3.12). It is written to
   `build/lambda.zip`, and the same inputs give the same bytes on Windows and Linux.

   ```sh
   uv run python infra/build_lambda.py
   ```

2. **Bootstrap, once per account.** This uses local state, which stays in
   `infra/terraform/bootstrap/terraform.tfstate` on your machine. Keep that file until teardown.

   ```sh
   cp infra/terraform/bootstrap/terraform.tfvars.example infra/terraform/bootstrap/terraform.tfvars
   # edit terraform.tfvars: budget_email (git-ignored)
   terraform -chdir=infra/terraform/bootstrap init
   terraform -chdir=infra/terraform/bootstrap plan
   terraform -chdir=infra/terraform/bootstrap apply
   terraform -chdir=infra/terraform/bootstrap output
   ```

3. **App stack.** Copy `infra/terraform/backend.hcl.example` to `backend.hcl` and fill in the
   bucket from the bootstrap output. Then:

   ```sh
   terraform -chdir=infra/terraform init -backend-config=backend.hcl
   terraform -chdir=infra/terraform plan
   terraform -chdir=infra/terraform apply
   ```

   This creates no schedule: ingest runs only when invoked, as in the smoke test below. Add
   `-var enable_schedule=true` to `plan` and `apply` for one schedule per source
   (`schedule_expression`, default `rate(1 day)`).

## Deploy from GitHub Actions (optional)

`ci` runs tests, lint and `terraform validate` on every pull request and push to `main`, with no AWS
access. `deploy` runs only when started by hand (Actions, then deploy, then Run workflow) on
`main`.

One-time setup in the GitHub repository settings:

1. Create an environment named `aws`. The deploy role trusts only jobs in this environment. Adding
   yourself as a required reviewer gives a second confirmation before each deploy.
2. Add these environment (or repository) variables from the bootstrap outputs: `AWS_REGION`,
   `AWS_DEPLOY_ROLE_ARN` and `TF_STATE_BUCKET`. None of them is a secret, and no AWS keys are stored.

The deploy role can manage only `threatlens-*` resources, and any role it creates must carry the
`threatlens-app-boundary` permissions boundary.

If the deploy fails with `Not authorized to perform sts:AssumeRoleWithWebIdentity`, the token's
subject does not match the role's trust policy. CloudTrail records the subject GitHub sent:

```sh
aws cloudtrail lookup-events --region ap-southeast-2 --max-results 5 \
  --lookup-attributes AttributeKey=EventName,AttributeValue=AssumeRoleWithWebIdentity \
  --query 'Events[].CloudTrailEvent' --output text | grep -o '"userName":"[^"]*"'
aws iam get-role --role-name threatlens-ci-deploy --query 'Role.AssumeRolePolicyDocument'
```

The trust policy is built from `github_repository`, `github_owner_id`, `github_repository_id` and
`github_environment` in the bootstrap stack.

## Smoke test after a deploy

Run one ingest by hand, then check what it produced:

```sh
aws lambda invoke --region ap-southeast-2 --function-name threatlens-ingest   --cli-binary-format raw-in-base64-out --payload '{"source":"urlhaus"}' out.json && cat out.json
aws logs tail /aws/lambda/threatlens-normalise --region ap-southeast-2 --since 10m
aws dynamodb scan --region ap-southeast-2 --table-name threatlens-evidence --select COUNT
```

The normalise log line reports counts only (`evidence_new`, `evidence_repeated`, `rejected`). It
never contains feed text. A second ingest of the same feed should report `evidence_new: 0`; the
expected counts are in [evaluation.md](evaluation.md).

- In Git Bash on Windows, run `export MSYS_NO_PATHCONV=1` first. Otherwise Git Bash rewrites
  `/aws/lambda/...` into a Windows path and the log commands fail.
- With `enable_schedule=true`, the schedules run once as soon as they are created, so expect
  scheduled ingest runs in the logs next to yours. A scheduled run that fails is retried twice,
  then dropped; look for `ERROR` lines in `/aws/lambda/threatlens-ingest`.
- To draft findings from what you ingested, run the report job with `--evidence dynamodb` and
  today's UTC date (see "Draft findings").

## Failed snapshots and the dead-letter queue

A snapshot that fails three times moves to `threatlens-snapshots-dlq` and stays there for 14 days.
Each failure is logged as `snapshot_failed` with an error type and a fixed reason code, such as
`sha256_mismatch` or `too_large`.

```sh
aws logs filter-log-events --region ap-southeast-2 --log-group-name /aws/lambda/threatlens-normalise   --filter-pattern snapshot_failed
aws sqs get-queue-attributes --region ap-southeast-2 --attribute-names ApproximateNumberOfMessages   --queue-url "$(terraform -chdir=infra/terraform output -raw dead_letter_queue_url)"
```

After fixing the cause, move the messages back to the main queue. Reprocessing is safe: evidence
writes are idempotent.

```sh
aws sqs start-message-move-task --region ap-southeast-2   --source-arn arn:aws:sqs:ap-southeast-2:<account-id>:threatlens-snapshots-dlq
```

## Teardown

See "Teardown" in the README. Destroying the app stack alone stops everything that runs or
bills; destroy bootstrap after it only if you want nothing left. Check what a destroy will remove
first:

```sh
terraform -chdir=infra/terraform plan -destroy
```

## Enabling live ingestion (not yet)

Live ingestion stays off until the owner confirms an abuse.ch Auth-Key and a not-for-profit use.
Before switching it on, check the items under "To verify before live ingestion" in
`docs/architecture.md`. The ingest function accepts only `SOURCE_MODE=fixtures` today; any other
value makes it fail at start-up.
