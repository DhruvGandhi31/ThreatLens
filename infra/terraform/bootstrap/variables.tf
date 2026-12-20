variable "region" {
  description = "Region for the state bucket and the app stack. Sydney, so the agent can use Bedrock's AU inference profile."
  type        = string
  default     = "ap-southeast-2"
}

variable "github_repository" {
  description = "owner/name of the GitHub repository allowed to deploy."
  type        = string
  default     = "DhruvGandhi31/ThreatLens"
}

variable "github_owner_id" {
  description = "Numeric ID of the repository owner, part of GitHub's OIDC subject. Public: owner.id in https://api.github.com/repos/OWNER/NAME."
  type        = number
  default     = 96539582
}

variable "github_repository_id" {
  description = "Numeric ID of the repository, part of GitHub's OIDC subject. Public: id in the same API response."
  type        = number
  default     = 1503491492
}

variable "github_environment" {
  description = "GitHub environment the deploy job runs in. Only jobs in it can assume the deploy role."
  type        = string
  default     = "aws"
}

variable "budget_email" {
  description = "Where AWS Budgets sends cost alerts. Set it in terraform.tfvars (not committed)."
  type        = string
  sensitive   = true

  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.budget_email))
    error_message = "budget_email must be an email address."
  }
}

variable "monthly_budget_usd" {
  description = "Monthly cost budget for the whole account, in USD. An alert is sent when the month's forecast passes it."
  type        = number
  default     = 20
}

variable "alert_thresholds_usd" {
  description = "Actual spend this month, in USD, at which an alert email is sent."
  type        = list(number)
  default     = [5, 10, 20]
}
