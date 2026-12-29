#!/usr/bin/env bash
# Témoin de RPO : un enregistrement numéroté toutes les 10 s, un fichier chaque minute.
# La numérotation est continue : un trou révèle une perte au milieu des données.
set -uo pipefail
folder=/var/lib/gitea/temoin
mkdir -p "$folder"
last_minute=""

while true; do
  psql -qAtX -c "INSERT INTO temoin.enregistrements
    SELECT coalesce(max(numero), 0) + 1, clock_timestamp() FROM temoin.enregistrements" ||
    echo "base injoignable, nouvel essai dans 10 s" >&2

  minute="$(date -u +%Y-%m-%dT%H:%M)"
  if [ "$minute" != "$last_minute" ]; then
    previous="$(find "$folder" -name '*.txt' -printf '%f\n' | sort | tail -n 1)"
    previous="${previous%.txt}"
    number=$((10#${previous:-0} + 1))
    name="$(printf '%09d' "$number")"
    content="$number $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    # Écriture puis renommage : une sauvegarde ne voit jamais un fichier à moitié écrit.
    printf '%s\n%s\n' "$content" "$(printf '%s' "$content" | sha256sum | cut -d' ' -f1)" >"$folder/.$name.tmp"
    mv "$folder/.$name.tmp" "$folder/$name.txt"
    last_minute="$minute"
  fi
  sleep 10
done
