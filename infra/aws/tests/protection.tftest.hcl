# Vérifie la configuration AWS sans compte ni dépense : le fournisseur est simulé.

mock_provider "aws" {}

variables {
  backup_bucket  = "phoenix-test-sauvegardes"
  sandbox_bucket = "phoenix-test-essais"
  budget_email   = "responsable@example.org"
}

run "protection_du_stockage" {
  command = apply

  assert {
    condition     = module.backups.object_lock == { mode = "GOVERNANCE", days = 1 }
    error_message = "Le bucket de sauvegarde doit être verrouillé un jour en mode Governance."
  }
  assert {
    condition     = module.sandbox.object_lock == null
    error_message = "Le bucket d'essai ne doit pas être verrouillé."
  }
}

run "droits_du_service_de_sauvegarde" {
  command = apply

  assert {
    condition = length(setintersection(
      toset(flatten([for s in module.access.policies.writer.Statement : s.Action])),
      toset(["s3:*", "s3:DeleteObjectVersion", "s3:BypassGovernanceRetention", "s3:PutObjectRetention",
      "s3:PutBucketObjectLockConfiguration", "s3:PutBucketVersioning", "s3:PutLifecycleConfiguration"])
    )) == 0
    error_message = "Le service de sauvegarde ne doit pas pouvoir lever la protection."
  }
  assert {
    condition = alltrue(flatten([
      for s in module.access.policies.reader.Statement : [
        for action in s.Action : startswith(action, "s3:Get") || startswith(action, "s3:List") ||
        (action == "s3:PutObject" && alltrue([for r in s.Resource : endswith(r, "velero/restores/*")]))
      ]
    ]))
    error_message = "Le compte de reprise ne doit écrire que les journaux de restauration."
  }
}

run "alerte_de_budget" {
  command = apply

  assert {
    condition     = aws_budgets_budget.monthly.limit_amount == "5"
    error_message = "Le budget doit être plafonné à 5."
  }
  assert {
    condition     = alltrue([for n in aws_budgets_budget.monthly.notification : n.threshold == 60])
    error_message = "L'alerte doit partir à 60 % du budget, soit 3."
  }
}

run "duree_de_verrou_excessive_refusee" {
  command = plan
  variables {
    lock_days = 30
  }
  expect_failures = [var.lock_days]
}
