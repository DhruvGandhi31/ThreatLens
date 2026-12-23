variable "region" {
  description = "Must match the bootstrap stack's region."
  type        = string
  default     = "ap-southeast-2"
}

variable "lambda_package" {
  description = "Path to the zip built by infra/build_lambda.py. Empty means build/lambda.zip at the repo root."
  type        = string
  default     = ""
}

variable "enable_schedule" {
  description = "Create the ingest schedules. Off: ingest runs only when invoked by hand (see the README)."
  type        = bool
  default     = false
}

variable "schedule_expression" {
  description = "How often each source is ingested (EventBridge Scheduler syntax)."
  type        = string
  default     = "rate(1 day)"
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention for both functions."
  type        = number
  default     = 14
}
