"""Réglages, chemins et petites fonctions partagées."""

import datetime as dt
import functools
import os
import pathlib
import subprocess

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
STATE = ROOT / "state"
REPORTS = ROOT / "reports"
SECRETS = ROOT / "secrets"
OVERRIDES = ROOT / "config" / "local.yml"
OUTAGE_FILE = STATE / "outage.json"


class PhoenixError(Exception):
    """Erreur attendue, affichée sans trace d'appel."""


class FatalError(PhoenixError):
    """Échec définitif : inutile de réessayer ou d'attendre la fin d'un délai."""


@functools.cache
def settings() -> dict:
    values = {}
    for name in ("versions.yml", "phoenix.yml", "local.yml"):
        path = ROOT / "config" / name
        if path.exists():
            values.update(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    # PHOENIX_SET_BACKUP_PREFIX=… remplace « backup_prefix » pour une seule exécution.
    for key in values:
        if (override := os.environ.get(f"PHOENIX_SET_{key.upper()}")) is not None:
            values[key] = yaml.safe_load(override) if override else ""
    return values


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def parse_time(value: str) -> dt.datetime:
    """Lit une date ISO 8601 et refuse celles sans fuseau, sources d'erreurs de RPO."""
    try:
        parsed = dt.datetime.fromisoformat(value)
    except ValueError as error:
        raise PhoenixError(f"Date invalide : {value!r}") from error
    if parsed.tzinfo is None:
        raise PhoenixError(f"Date sans fuseau horaire : {value!r} (exemple : 2027-03-01T10:00:00Z)")
    return parsed.astimezone(dt.UTC)


def iso(value: dt.datetime) -> str:
    return value.astimezone(dt.UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def run(command: list[str], *, check: bool = True, stdin: str | None = None, env: dict | None = None):
    """Lance une commande et rend son résultat ; l'erreur contient la sortie utile."""
    result = subprocess.run(
        command,
        input=stdin,
        capture_output=True,
        text=True,
        env={**os.environ, **(env or {})},
        check=False,
    )
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()[-800:]
        raise PhoenixError(f"Échec de {' '.join(command[:4])}… : {detail}")
    return result
