# Stockage local : mêmes modules que sur AWS, appliqués à RustFS.
# Les identifiants d'administration arrivent par AWS_ACCESS_KEY_ID et AWS_SECRET_ACCESS_KEY.

terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
  backend "local" {
    path = "../../state/terraform-local.tfstate"
  }
}

variable "endpoint" { type = string }
variable "region" { type = string }
variable "backup_bucket" { type = string }
variable "sandbox_bucket" { type = string }
variable "lock_mode" { type = string }
variable "lock_days" { type = number }
variable "noncurrent_days" { type = number }

provider "aws" {
  region                      = var.region
  s3_use_path_style           = true
  skip_credentials_validation = true
  skip_metadata_api_check     = true
  skip_requesting_account_id  = true
  skip_region_validation      = true
  endpoints {
    s3 = var.endpoint
  }
}

module "backups" {
  source          = "../modules/backup-bucket"
  name            = var.backup_bucket
  lock_mode       = var.lock_mode
  lock_days       = var.lock_days
  noncurrent_days = var.noncurrent_days
  require_tls     = false # RustFS n'écoute qu'en TLS
}

module "sandbox" {
  source          = "../modules/backup-bucket"
  name            = var.sandbox_bucket
  object_lock     = false
  noncurrent_days = 1
  require_tls     = false
}

module "access" {
  source  = "../modules/access-policies"
  buckets = [var.backup_bucket, var.sandbox_bucket]
}

output "policies" {
  value = module.access.policies
}
