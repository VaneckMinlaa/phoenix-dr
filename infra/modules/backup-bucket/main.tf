# Bucket de sauvegarde versionné, chiffré, privé et, si demandé, verrouillé.

terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

variable "name" {
  description = "Nom du bucket (unique au monde sur AWS)."
  type        = string
}

variable "object_lock" {
  description = "Active Object Lock. Ce choix se fait à la création du bucket."
  type        = bool
  default     = true
}

variable "lock_mode" {
  description = "GOVERNANCE (levable par un administrateur) ou COMPLIANCE (par personne)."
  type        = string
  default     = "GOVERNANCE"

  validation {
    condition     = contains(["GOVERNANCE", "COMPLIANCE"], var.lock_mode)
    error_message = "Le mode doit être GOVERNANCE ou COMPLIANCE."
  }
}

variable "lock_days" {
  description = "Durée de protection de chaque version, en jours."
  type        = number
  default     = 1

  validation {
    condition     = var.lock_days >= 1 && var.lock_days <= 7
    error_message = "La protection doit durer de 1 à 7 jours, pour ne pas facturer d'objets oubliés."
  }
}

variable "noncurrent_days" {
  description = "Conservation des versions remplacées ou supprimées, en jours."
  type        = number
  default     = 7
}

variable "require_tls" {
  description = "Refuse par une règle de bucket tout accès sans TLS."
  type        = bool
  default     = true
}

resource "aws_s3_bucket" "this" {
  bucket              = var.name
  object_lock_enabled = var.object_lock
}

resource "aws_s3_bucket_versioning" "this" {
  bucket = aws_s3_bucket.this.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_object_lock_configuration" "this" {
  count  = var.object_lock ? 1 : 0
  bucket = aws_s3_bucket.this.id
  rule {
    default_retention {
      mode = var.lock_mode
      days = var.lock_days
    }
  }
  depends_on = [aws_s3_bucket_versioning.this]
}

resource "aws_s3_bucket_server_side_encryption_configuration" "this" {
  bucket = aws_s3_bucket.this.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "this" {
  bucket                  = aws_s3_bucket.this.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Barman et Velero suppriment leurs sauvegardes expirées ; sur un bucket versionné,
# les versions restent. Cette règle les efface ensuite, une fois le verrou levé.
resource "aws_s3_bucket_lifecycle_configuration" "this" {
  bucket = aws_s3_bucket.this.id
  rule {
    id     = "nettoyage-des-anciennes-versions"
    status = "Enabled"
    filter {
      prefix = ""
    }
    noncurrent_version_expiration {
      noncurrent_days = var.noncurrent_days
    }
    expiration {
      expired_object_delete_marker = true
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
  depends_on = [aws_s3_bucket_versioning.this]
}

resource "aws_s3_bucket_policy" "tls" {
  count  = var.require_tls ? 1 : 0
  bucket = aws_s3_bucket.this.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "RefuserSansTLS"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = ["arn:aws:s3:::${var.name}", "arn:aws:s3:::${var.name}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.this]
}

output "name" {
  value = aws_s3_bucket.this.id
}

output "object_lock" {
  description = "Protection par défaut du bucket, ou null."
  value       = var.object_lock ? { mode = var.lock_mode, days = var.lock_days } : null
}
