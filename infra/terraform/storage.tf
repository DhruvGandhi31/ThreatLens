data "aws_caller_identity" "current" {}

locals {
  account      = data.aws_caller_identity.current.account_id
  boundary_arn = "arn:aws:iam::${local.account}:policy/threatlens-app-boundary" # from ./bootstrap
}

# --- Raw snapshots: stored unchanged, one object per source per scheduled run ---------------

resource "aws_s3_bucket" "raw" {
  bucket        = "threatlens-raw-${local.account}-${var.region}"
  force_destroy = true # teardown removes the synthetic snapshots with the bucket
}

resource "aws_s3_bucket_server_side_encryption_configuration" "raw" {
  bucket = aws_s3_bucket.raw.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "raw" {
  bucket                  = aws_s3_bucket.raw.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

data "aws_iam_policy_document" "raw_tls_only" {
  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.raw.arn, "${aws_s3_bucket.raw.arn}/*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "raw" {
  bucket     = aws_s3_bucket.raw.id
  policy     = data.aws_iam_policy_document.raw_tls_only.json
  depends_on = [aws_s3_bucket_public_access_block.raw]
}

# --- Snapshot queue and its dead-letter queue ----------------------------------------------

resource "aws_sqs_queue" "snapshots_dlq" {
  name                      = "threatlens-snapshots-dlq"
  message_retention_seconds = 1209600 # 14 days, the maximum
  sqs_managed_sse_enabled   = true
}

resource "aws_sqs_queue" "snapshots" {
  name                    = "threatlens-snapshots"
  sqs_managed_sse_enabled = true
  # AWS guidance for Lambda consumers: at least six times the function timeout.
  visibility_timeout_seconds = 6 * local.normalise_timeout
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.snapshots_dlq.arn
    maxReceiveCount     = 3
  })
}

# --- Evidence index ------------------------------------------------------------------------

resource "aws_dynamodb_table" "evidence" {
  name                        = "threatlens-evidence"
  billing_mode                = "PAY_PER_REQUEST"
  hash_key                    = "pk" # indicator_id
  range_key                   = "sk" # "META" or "EV#<evidence_id>"
  deletion_protection_enabled = false

  attribute {
    name = "pk"
    type = "S"
  }

  attribute {
    name = "sk"
    type = "S"
  }
}
