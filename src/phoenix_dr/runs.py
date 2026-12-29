"""Dossier d'une exécution : tout ce qui alimente le rapport y est consigné."""

import datetime as dt
import json
import os
import pathlib
import subprocess

from .config import OUTAGE_FILE, ROOT, SECRETS, STATE, PhoenixError, iso, parse_time, settings, utcnow


def new_id() -> str:
    return utcnow().strftime("%Y%m%dt%H%M%S")


def folder(run_id: str) -> pathlib.Path:
    return STATE / "runs" / run_id


def write(run_id: str, name: str, value) -> None:
    path = folder(run_id) / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")


def read(run_id: str, name: str, default=None):
    path = folder(run_id) / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def mark(run_id: str, step: str) -> None:
    """Date une étape, pour décomposer le RTO dans le rapport."""
    write(run_id, "timeline", [*read(run_id, "timeline", []), {"step": step, "at": iso(utcnow())}])


def outage(explicit: str | None) -> tuple[dt.datetime, str]:
    """Instant de la panne : donné, enregistré par « disaster », ou à défaut maintenant."""
    if explicit:
        moment = parse_time(explicit)
        if moment > utcnow():
            raise PhoenixError("L'instant de la panne est dans le futur.")
        return moment, "indiqué par le responsable"
    if OUTAGE_FILE.exists():
        return parse_time(json.loads(OUTAGE_FILE.read_text(encoding="utf-8"))["at"]), "relevé par la simulation"
    return utcnow(), "début de la reprise (panne non datée)"


def playbook(name: str, run_id: str, cluster: str, **extra) -> bool:
    """Lance un playbook ; les réglages Python et Ansible viennent ainsi de la même source."""
    values = settings() | {
        "run_id": run_id,
        "run_dir": str(folder(run_id)),
        "repo_dir": str(ROOT),
        "roles_dir": str(ROOT / "ansible" / "roles"),
        "secrets_dir": str(SECRETS),
        "cluster_name": cluster,
        "drill": False,
    }
    write(run_id, "vars", values | extra)
    command = ["ansible-playbook", str(ROOT / "ansible" / "playbooks" / f"{name}.yml")]
    command += ["--extra-vars", f"@{folder(run_id) / 'vars.json'}"]
    environment = {**os.environ, "KUBECONFIG": str(STATE / "kube" / f"{cluster}.yml"), "PYTHONWARNINGS": "ignore"}
    with (folder(run_id) / f"{name}.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=environment, cwd=ROOT / "ansible"
        )
        for line in process.stdout:
            if line.startswith("TASK "):
                line = f"{utcnow():%H:%M:%S} {line}"  # situe les étapes lentes
            log.write(line)
            print(line, end="")
        return process.wait() == 0
