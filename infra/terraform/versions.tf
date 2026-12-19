# The app stack. State lives in the bucket created by ./bootstrap; pass its name and region at
# init: `terraform init -backend-config=backend.hcl` (see backend.hcl.example).

terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }

  backend "s3" {
    key          = "app/terraform.tfstate"
    use_lockfile = true
    encrypt      = true
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project   = "threatlens"
      ManagedBy = "terraform"
      Stack     = "app"
    }
  }
}
