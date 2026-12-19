output "raw_bucket" {
  value = aws_s3_bucket.raw.id
}

output "snapshot_queue_url" {
  value = aws_sqs_queue.snapshots.url
}

output "dead_letter_queue_url" {
  value = aws_sqs_queue.snapshots_dlq.url
}

output "evidence_table" {
  value = aws_dynamodb_table.evidence.name
}

output "ingest_function" {
  value = aws_lambda_function.ingest.function_name
}

output "normalise_function" {
  value = aws_lambda_function.normalise.function_name
}
