# Runbook

Local checks need only uv. The AWS steps need Terraform 1.10 or later, the AWS CLI, and credentials
for the target account. The AWS steps below were first run on 2026-12-20 from a Windows machine. The
GitHub Actions deploy first succeeded on the same day.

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
- The schedules ran once as soon as they were created on the first deploy, so expect scheduled
  ingest runs in the logs next to yours. A run that fails is retried twice by Lambda, then dropped;
  look for `ERROR` lines in `/aws/lambda/threatlens-ingest`.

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

See "Teardown" in the README. Destroy the app stack first, then bootstrap.

## Enabling live ingestion (not yet)

Live ingestion stays off until the owner confirms an abuse.ch Auth-Key and a not-for-profit use.
Before switching it on, check the items under "To verify before live ingestion" in
`docs/architecture.md`. The ingest function accepts only `SOURCE_MODE=fixtures` today; any other
value makes it fail at start-up.
