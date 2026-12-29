# Droits du service de sauvegarde (écriture) et de la reprise (lecture).
# Aucun des deux ne peut effacer une version, lever un verrou ou régler le bucket.

variable "buckets" {
  description = "Noms des buckets concernés."
  type        = list(string)
}

locals {
  buckets = [for name in var.buckets : "arn:aws:s3:::${name}"]
  objects = [for name in var.buckets : "arn:aws:s3:::${name}/*"]
}

output "policies" {
  description = "Une politique IAM par rôle."
  value = {
    writer = {
      Version = "2012-10-17"
      Statement = [
        {
          Sid      = "ListerLesSauvegardes"
          Effect   = "Allow"
          Action   = ["s3:ListBucket", "s3:GetBucketLocation", "s3:ListBucketMultipartUploads"]
          Resource = local.buckets
        },
        {
          # DeleteObject pose seulement un marqueur : la version protégée reste en place.
          Sid    = "EcrireLesSauvegardes"
          Effect = "Allow"
          Action = [
            "s3:GetObject", "s3:PutObject", "s3:DeleteObject",
            "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts",
          ]
          Resource = local.objects
        },
      ]
    }
    reader = {
      Version = "2012-10-17"
      Statement = [
        {
          Sid      = "ListerLesSauvegardes"
          Effect   = "Allow"
          Action   = ["s3:ListBucket", "s3:ListBucketVersions", "s3:GetBucketLocation"]
          Resource = local.buckets
        },
        {
          Sid      = "LireLesSauvegardes"
          Effect   = "Allow"
          Action   = ["s3:GetObject", "s3:GetObjectVersion"]
          Resource = local.objects
        },
      ]
    }
  }
}
