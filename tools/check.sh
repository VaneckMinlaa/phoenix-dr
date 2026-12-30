#!/usr/bin/env bash
# Contrôles rapides, sans cluster : mêmes commandes en local (./phoenix shell tools/check.sh) et en CI.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
export PHOENIX_VAULT_PASSWORD="${PHOENIX_VAULT_PASSWORD:-controle-sans-secret}" PYTHONWARNINGS=ignore
logs="$(mktemp -d)"
declare -A jobs

start() { # nom, commande
  bash -c "$2" >"$logs/$1" 2>&1 &
  jobs[$1]=$!
}

start python-style 'ruff check . && ruff format --check .'
start python-tests 'python -m pytest'
start yaml 'yamllint --strict .'
start ansible 'cd ansible && ansible-lint --offline'
start terraform 'terraform fmt -check -recursive infra &&
  cd infra/aws && terraform init -backend=false -input=false -no-color && terraform validate -no-color &&
  terraform test -no-color &&
  cd ../local && terraform init -backend=false -input=false -no-color && terraform validate -no-color'
start secrets 'gitleaks git --no-banner --redact .'

failed=0
for name in "${!jobs[@]}"; do
  if wait "${jobs[$name]}"; then
    echo "[ok]    $name"
  else
    echo "[ÉCHEC] $name"
    cat "$logs/$name"
    failed=1
  fi
done
exit "$failed"
