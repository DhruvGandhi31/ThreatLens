# One-time account setup, applied from the owner's machine with local state.
# Everything else lives in ../ (the app stack), which keeps its state in the bucket made here.

terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project   = "threatlens"
      ManagedBy = "terraform"
      Stack     = "bootstrap"
    }
  }
}
