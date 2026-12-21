terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project   = "secure-pipeline-demo"
      Purpose   = "ephemeral-test"
      RunId     = var.run_id
      ManagedBy = "terraform"
    }
  }
}
