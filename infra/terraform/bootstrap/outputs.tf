output "state_bucket" {
  description = "GitHub variable TF_STATE_BUCKET, and `bucket` in ../backend.hcl."
  value       = aws_s3_bucket.state.id
}

output "deploy_role_arn" {
  description = "GitHub variable AWS_DEPLOY_ROLE_ARN."
  value       = aws_iam_role.deploy.arn
}

output "region" {
  description = "GitHub variable AWS_REGION, and `region` in ../backend.hcl."
  value       = var.region
}

output "app_boundary_arn" {
  description = "Permissions boundary every app role must carry."
  value       = aws_iam_policy.app_boundary.arn
}
