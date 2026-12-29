# Stockage Amazon S3 : buckets, comptes séparés et alerte de budget.
# À appliquer avec un compte administrateur distinct des comptes créés ici.

terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
  backend "local" {
    path = "../../state/terraform-aws.tfstate"
  }
}

variable "region" {
  type    = string
  default = "eu-west-3"
}

variable "backup_bucket" {
  description = "Nom unique au monde, à reporter dans config/local.yml."
  type        = string
}

variable "sandbox_bucket" {
  description = "Nom unique au monde du bucket d'essai."
  type        = string
}

variable "lock_mode" {
  type    = string
  default = "GOVERNANCE"
}

variable "lock_days" {
  type    = number
  default = 1

  validation {
    condition     = var.lock_days >= 1 && var.lock_days <= 7
    error_message = "La protection doit durer de 1 à 7 jours."
  }
}

variable "noncurrent_days" {
  type    = number
  default = 7
}

variable "budget_email" {
  description = "Adresse qui reçoit l'alerte de dépense."
  type        = string
}

variable "budget_limit_usd" {
  description = "Plafond mensuel. AWS Budgets compte en dollars."
  type        = number
  default     = 5
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { Project = "phoenix-dr" }
  }
}

module "backups" {
  source          = "../modules/backup-bucket"
  name            = var.backup_bucket
  lock_mode       = var.lock_mode
  lock_days       = var.lock_days
  noncurrent_days = var.noncurrent_days
}

module "sandbox" {
  source          = "../modules/backup-bucket"
  name            = var.sandbox_bucket
  object_lock     = false
  noncurrent_days = 1
}

module "access" {
  source  = "../modules/access-policies"
  buckets = [var.backup_bucket, var.sandbox_bucket]
}

# Les clés d'accès se créent à la main puis vont dans le coffre :
# gérées par Terraform, elles seraient en clair dans son état.
resource "aws_iam_user" "role" {
  for_each = { writer = "phoenix-sauvegarde", reader = "phoenix-reprise" }
  name     = each.value
}

resource "aws_iam_user_policy" "role" {
  for_each = aws_iam_user.role
  name     = "acces-aux-sauvegardes"
  user     = each.value.name
  policy   = jsonencode(module.access.policies[each.key])
}

resource "aws_budgets_budget" "monthly" {
  name         = "phoenix-dr"
  budget_type  = "COST"
  limit_amount = tostring(var.budget_limit_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  dynamic "notification" {
    for_each = { reel = "ACTUAL", prevu = "FORECASTED" }
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = 60 # 3 sur 5
      threshold_type             = "PERCENTAGE"
      notification_type          = notification.value
      subscriber_email_addresses = [var.budget_email]
    }
  }
}

output "iam_users" {
  value = { for role, user in aws_iam_user.role : role => user.name }
}
