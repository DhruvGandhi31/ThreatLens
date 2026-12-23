# One schedule per source. The scheduled time is passed in, so a retried run writes the same
# snapshot key instead of a new one.
#
# Off by default (enable_schedule): ingesting the same synthetic fixtures every day adds nothing.
# Real-world use with live feeds is meant to run on this schedule; see the README.

resource "aws_iam_role" "scheduler" {
  count = var.enable_schedule ? 1 : 0

  name                 = "threatlens-app-scheduler"
  assume_role_policy   = data.aws_iam_policy_document.scheduler_trust.json
  permissions_boundary = local.boundary_arn
}

data "aws_iam_policy_document" "scheduler_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account]
    }
  }
}

data "aws_iam_policy_document" "scheduler" {
  statement {
    sid       = "InvokeIngest"
    actions   = ["lambda:InvokeFunction"]
    resources = [aws_lambda_function.ingest.arn]
  }
}

resource "aws_iam_role_policy" "scheduler" {
  count = var.enable_schedule ? 1 : 0

  name   = "invoke-ingest"
  role   = aws_iam_role.scheduler[0].id
  policy = data.aws_iam_policy_document.scheduler.json
}

resource "aws_scheduler_schedule" "ingest" {
  for_each = var.enable_schedule ? toset(["urlhaus", "threatfox"]) : toset([])

  name                = "threatlens-ingest-${each.key}"
  description         = "Snapshot ${each.key} (fixture mode)."
  schedule_expression = var.schedule_expression

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.ingest.arn
    role_arn = aws_iam_role.scheduler[0].arn
    # A plain string, not jsonencode: jsonencode writes < and > as \u003c and \u003e, and Scheduler
    # only substitutes the literal placeholder, so the function would receive the placeholder text.
    input = "{\"source\": \"${each.key}\", \"scheduled_time\": \"<aws.scheduler.scheduled-time>\"}"

    retry_policy {
      maximum_retry_attempts       = 2
      maximum_event_age_in_seconds = 3600
    }
  }
}
