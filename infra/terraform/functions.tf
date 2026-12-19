locals {
  package           = var.lambda_package != "" ? var.lambda_package : "${path.module}/../../build/lambda.zip"
  ingest_timeout    = 30
  normalise_timeout = 120
}

data "aws_iam_policy_document" "lambda_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

# --- Ingest: fixture snapshot -> S3 -> queue -----------------------------------------------

resource "aws_cloudwatch_log_group" "ingest" {
  name              = "/aws/lambda/threatlens-ingest"
  retention_in_days = var.log_retention_days
}

resource "aws_iam_role" "ingest" {
  name                 = "threatlens-app-ingest"
  assume_role_policy   = data.aws_iam_policy_document.lambda_trust.json
  permissions_boundary = local.boundary_arn
}

data "aws_iam_policy_document" "ingest" {
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.ingest.arn}:*"]
  }
  statement {
    sid       = "WriteSnapshots"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.raw.arn}/raw/*"]
  }
  statement {
    sid       = "QueueSnapshots"
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.snapshots.arn]
  }
}

resource "aws_iam_role_policy" "ingest" {
  name   = "ingest"
  role   = aws_iam_role.ingest.id
  policy = data.aws_iam_policy_document.ingest.json
}

resource "aws_lambda_function" "ingest" {
  function_name    = "threatlens-ingest"
  description      = "Stores one source's snapshot in S3 and queues it. Fixture mode only."
  role             = aws_iam_role.ingest.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "ingestion.handler.handler"
  filename         = local.package
  source_code_hash = filebase64sha256(local.package)
  memory_size      = 256
  timeout          = local.ingest_timeout

  environment {
    variables = {
      RAW_BUCKET  = aws_s3_bucket.raw.id
      QUEUE_URL   = aws_sqs_queue.snapshots.url
      SOURCE_MODE = "fixtures"
    }
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.ingest.name
  }

  depends_on = [aws_iam_role_policy.ingest]
}

# --- Normalise: queue -> S3 snapshot -> evidence index -------------------------------------

resource "aws_cloudwatch_log_group" "normalise" {
  name              = "/aws/lambda/threatlens-normalise"
  retention_in_days = var.log_retention_days
}

resource "aws_iam_role" "normalise" {
  name                 = "threatlens-app-normalise"
  assume_role_policy   = data.aws_iam_policy_document.lambda_trust.json
  permissions_boundary = local.boundary_arn
}

data "aws_iam_policy_document" "normalise" {
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.normalise.arn}:*"]
  }
  statement {
    sid       = "ReadSnapshots"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.raw.arn}/raw/*"]
  }
  statement {
    sid = "ConsumeQueue"
    actions = [
      "sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes",
      "sqs:ChangeMessageVisibility",
    ]
    resources = [aws_sqs_queue.snapshots.arn]
  }
  statement {
    sid       = "WriteEvidence"
    actions   = ["dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.evidence.arn]
  }
}

resource "aws_iam_role_policy" "normalise" {
  name   = "normalise"
  role   = aws_iam_role.normalise.id
  policy = data.aws_iam_policy_document.normalise.json
}

resource "aws_lambda_function" "normalise" {
  function_name    = "threatlens-normalise"
  description      = "Normalises a queued snapshot and upserts evidence with provenance."
  role             = aws_iam_role.normalise.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "pipeline.handler.handler"
  filename         = local.package
  source_code_hash = filebase64sha256(local.package)
  memory_size      = 256
  timeout          = local.normalise_timeout

  environment {
    variables = {
      RAW_BUCKET = aws_s3_bucket.raw.id
      TABLE_NAME = aws_dynamodb_table.evidence.name
    }
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.normalise.name
  }

  depends_on = [aws_iam_role_policy.normalise]
}

resource "aws_lambda_event_source_mapping" "snapshots" {
  event_source_arn        = aws_sqs_queue.snapshots.arn
  function_name           = aws_lambda_function.normalise.arn
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]

  scaling_config {
    maximum_concurrency = 2 # the lowest allowed; snapshots are few and small
  }
}
