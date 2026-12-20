data "aws_caller_identity" "current" {}

locals {
  account = data.aws_caller_identity.current.account_id
  region  = var.region

  # GitHub's immutable OIDC subject (default for repositories created after 2026-07-15). The numeric
  # IDs stop a deleted and re-created repository with the same name from matching.
  repo_owner     = split("/", var.github_repository)[0]
  repo_name      = split("/", var.github_repository)[1]
  github_subject = "repo:${local.repo_owner}@${var.github_owner_id}/${local.repo_name}@${var.github_repository_id}:environment:${var.github_environment}"

  # Names the app stack uses. App roles must start with "threatlens-app-" and carry the boundary.
  state_bucket = "threatlens-tfstate-${local.account}"
  app_roles    = "arn:aws:iam::${local.account}:role/threatlens-app-*"
  app_buckets  = "arn:aws:s3:::threatlens-raw-*"
  app_queues   = "arn:aws:sqs:${local.region}:${local.account}:threatlens-*"
  app_tables   = "arn:aws:dynamodb:${local.region}:${local.account}:table/threatlens-*"
  app_function = "arn:aws:lambda:${local.region}:${local.account}:function:threatlens-*"
  app_logs     = "arn:aws:logs:${local.region}:${local.account}:log-group:/aws/lambda/threatlens-*"
  app_schedule = "arn:aws:scheduler:${local.region}:${local.account}:schedule/default/threatlens-*"
}

# --- Remote state for the app stack -------------------------------------------------------

resource "aws_s3_bucket" "state" {
  bucket        = local.state_bucket
  force_destroy = true # teardown: destroy the app stack first (README)
}

resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

data "aws_iam_policy_document" "state_tls_only" {
  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.state.arn, "${aws_s3_bucket.state.arn}/*"]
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

resource "aws_s3_bucket_policy" "state" {
  bucket     = aws_s3_bucket.state.id
  policy     = data.aws_iam_policy_document.state_tls_only.json
  depends_on = [aws_s3_bucket_public_access_block.state]
}

# --- Permissions boundary: the most any app role can ever do -------------------------------

data "aws_iam_policy_document" "app_boundary" {
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${local.app_logs}:*"]
  }
  statement {
    sid       = "RawSnapshots"
    actions   = ["s3:GetObject", "s3:PutObject"]
    resources = ["${local.app_buckets}/raw/*"]
  }
  statement {
    sid = "Queues"
    actions = [
      "sqs:SendMessage", "sqs:ReceiveMessage", "sqs:DeleteMessage",
      "sqs:GetQueueAttributes", "sqs:ChangeMessageVisibility",
    ]
    resources = [local.app_queues]
  }
  statement {
    sid       = "EvidenceIndex"
    actions   = ["dynamodb:GetItem", "dynamodb:Query", "dynamodb:UpdateItem"]
    resources = [local.app_tables]
  }
  statement {
    sid       = "InvokeAppFunctions"
    actions   = ["lambda:InvokeFunction"]
    resources = [local.app_function]
  }
}

resource "aws_iam_policy" "app_boundary" {
  name        = "threatlens-app-boundary"
  description = "Permissions boundary for every ThreatLens app role."
  policy      = data.aws_iam_policy_document.app_boundary.json
}

# --- GitHub Actions deploy role (OIDC, no long-lived keys) ---------------------------------

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_policy_document" "deploy_trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = [local.github_subject]
    }
  }
}

resource "aws_iam_role" "deploy" {
  name                 = "threatlens-ci-deploy"
  description          = "Assumed by the GitHub Actions deploy job to apply the app stack."
  assume_role_policy   = data.aws_iam_policy_document.deploy_trust.json
  max_session_duration = 3600
}

data "aws_iam_policy_document" "deploy" {
  statement {
    sid       = "StateList"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.state.arn]
  }
  statement {
    sid       = "StateObjects"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.state.arn}/app/*"]
  }
  statement {
    sid       = "AppBuckets"
    actions   = ["s3:*"]
    resources = [local.app_buckets, "${local.app_buckets}/*"]
  }
  statement {
    sid       = "AppQueues"
    actions   = ["sqs:*"]
    resources = [local.app_queues]
  }
  statement {
    sid       = "AppTables"
    actions   = ["dynamodb:*"]
    resources = [local.app_tables]
  }
  statement {
    sid       = "AppFunctions"
    actions   = ["lambda:*"]
    resources = [local.app_function]
  }
  statement {
    sid = "EventSourceMappings"
    actions = [
      "lambda:CreateEventSourceMapping", "lambda:GetEventSourceMapping",
      "lambda:UpdateEventSourceMapping", "lambda:DeleteEventSourceMapping",
      "lambda:ListEventSourceMappings", "lambda:ListTags", "lambda:TagResource",
      "lambda:UntagResource",
    ]
    resources = ["*"]
  }
  statement {
    sid       = "AppSchedules"
    actions   = ["scheduler:*"]
    resources = [local.app_schedule]
  }
  statement {
    sid = "AppLogGroups"
    actions = [
      "logs:CreateLogGroup", "logs:DeleteLogGroup", "logs:PutRetentionPolicy",
      "logs:DeleteRetentionPolicy", "logs:TagResource", "logs:UntagResource",
      "logs:ListTagsForResource", "logs:TagLogGroup", "logs:ListTagsLogGroup",
    ]
    resources = [local.app_logs, "${local.app_logs}:*"]
  }
  statement {
    sid       = "DescribeLogGroups"
    actions   = ["logs:DescribeLogGroups"]
    resources = ["*"]
  }
  statement {
    sid = "AppRolesWithBoundaryOnly"
    actions = [
      "iam:CreateRole", "iam:PutRolePolicy", "iam:DeleteRolePolicy",
      "iam:AttachRolePolicy", "iam:DetachRolePolicy", "iam:PutRolePermissionsBoundary",
    ]
    resources = [local.app_roles]
    condition {
      test     = "StringEquals"
      variable = "iam:PermissionsBoundary"
      values   = [aws_iam_policy.app_boundary.arn]
    }
  }
  statement {
    sid = "AppRolesManage"
    actions = [
      "iam:GetRole", "iam:GetRolePolicy", "iam:ListRolePolicies",
      "iam:ListAttachedRolePolicies", "iam:ListInstanceProfilesForRole", "iam:ListRoleTags",
      "iam:TagRole", "iam:UntagRole", "iam:UpdateRole", "iam:UpdateRoleDescription",
      "iam:UpdateAssumeRolePolicy", "iam:DeleteRole",
    ]
    resources = [local.app_roles]
  }
  statement {
    sid       = "PassAppRoles"
    actions   = ["iam:PassRole"]
    resources = [local.app_roles]
    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["lambda.amazonaws.com", "scheduler.amazonaws.com"]
    }
  }
}

resource "aws_iam_role_policy" "deploy" {
  name   = "deploy-app-stack"
  role   = aws_iam_role.deploy.id
  policy = data.aws_iam_policy_document.deploy.json
}

# --- Cost alert ----------------------------------------------------------------------------

resource "aws_budgets_budget" "monthly" {
  name         = "threatlens-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  dynamic "notification" {
    for_each = var.alert_thresholds_usd
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "ABSOLUTE_VALUE"
      notification_type          = "ACTUAL"
      subscriber_email_addresses = [var.budget_email]
    }
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.budget_email]
  }
}
