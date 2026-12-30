"""Contrôle quotidien, test planifié et surveillance de ce test (EF-09)."""

import os
import re
import time

from . import notify, report, selection, storage
from .config import PhoenixError, parse_time, run, settings, utcnow

SCHEDULER, WATCHDOG = "phoenix-planificateur", "phoenix-surveillance"
HOUR = 3600


def last_report_age() -> float | None:
    """Âge en jours du dernier rapport de reprise ou d'exercice, réussi ou non."""
    history = report.history()
    return (utcnow() - parse_time(history[-1]["date"])).total_seconds() / 86400 if history else None


def status() -> list[tuple[str, bool, str]]:
    """Lignes du contrôle quotidien : intitulé, état correct, détail."""
    now, lines = utcnow(), []
    s3, bucket = storage.client("reader"), settings()["backup_bucket"]

    def age(moment) -> int:
        return round((now - moment).total_seconds())

    try:
        chosen = selection.select(now)
        files, database = chosen["files"], chosen["database"]
        seconds = age(parse_time(files["candidates"][0]["start_time"]))
        lines.append(
            ("Fichiers", seconds < HOUR, f"{files['candidates'][0]['name']}, il y a {report.duration(seconds)}")
        )
        seconds = age(parse_time(database["chosen"]["end_time"]))
        lines.append(("Base complète", seconds < 26 * HOUR, f"il y a {report.duration(seconds)}"))
        for item in files["rejected"] + database["rejected"]:
            lines.append(("Sauvegarde inutilisable", False, f"{item['name']} : {item['reason']}"))
        prefix = f"postgres/{database['chosen']['server']}/wals/"
        wals = [item["LastModified"] for item in storage.list_objects(s3, bucket, prefix)]
        seconds = age(max(wals))
        lines.append(("Journaux PostgreSQL", seconds < 300, f"dernier il y a {report.duration(seconds)}"))
    except PhoenixError as error:
        lines.append(("Sauvegardes", False, str(error)))

    days, limit = last_report_age(), settings()["drill_max_age_days"]
    detail = "aucun rapport" if days is None else f"il y a {days:.1f} jour(s)"
    lines.append(("Dernier test de reprise", days is not None and days <= limit, detail))
    return lines


def tick() -> bool:
    """Lance l'exercice s'il est dû ; prévient le responsable en cas d'échec."""
    days = last_report_age()
    if days is not None and days < settings()["drill_every_days"]:
        return True
    from .recovery import recover

    try:
        result = recover(drill=True)
        if result["result"] == "RÉUSSITE" and result["targets_met"]:
            return True
        reason = report.markdown(result)
    except PhoenixError as error:
        reason = str(error)
    notify.send("échec du test de reprise planifié", reason)
    return False


def check() -> bool:
    """Prévient si aucun test n'a eu lieu depuis trop longtemps, quelle qu'en soit la cause."""
    days, limit = last_report_age(), settings()["drill_max_age_days"]
    if days is not None and days <= limit:
        return True
    detail = "Aucun rapport n'a jamais été produit." if days is None else f"Dernier rapport : il y a {days:.1f} jours."
    notify.send(f"aucun test de reprise depuis {limit} jours", f"{detail}\nVérifier le conteneur {SCHEDULER}.")
    return False


def loop(action, pause: int) -> None:
    """Boucle d'un service : une erreur est affichée et n'arrête pas la surveillance."""
    while True:
        try:
            action()
        except PhoenixError as error:
            print(f"{utcnow():%Y-%m-%d %H:%M} {error}", flush=True)
        time.sleep(pause)


def start_services() -> None:
    """Deux conteneurs distincts : l'arrêt du planificateur doit être vu par la surveillance."""
    repo, home, image = (os.environ.get(f"PHOENIX_{name}") for name in ("HOST_REPO", "HOST_HOME", "IMAGE"))
    if not (repo and home and image):
        raise PhoenixError("Lancer cette commande avec ./phoenix ou phoenix.ps1.")
    if not settings()["smtp_host"] or not settings()["alert_to"]:
        raise PhoenixError("Définir d'abord smtp_host et alert_to dans config/local.yml : sans eux, aucune alerte.")
    stop_services()
    for name, action in ((SCHEDULER, "run"), (WATCHDOG, "watch")):
        run([
            "docker", "run", "--detach", "--name", name, "--restart", "unless-stopped",
            "--network", settings()["docker_network"],
            "--volume", "/var/run/docker.sock:/var/run/docker.sock",
            "--volume", f"{repo}:/work", "--volume", f"{home}:/root/.phoenix-dr",
            image, "schedule", action,
        ])  # fmt: skip


def stop_services() -> None:
    for name in (SCHEDULER, WATCHDOG):
        run(["docker", "rm", "--force", name], check=False)


def services() -> str:
    listing = run(["docker", "ps", "--all", "--format", "{{.Names}}\t{{.Status}}"]).stdout
    found = [line for line in listing.splitlines() if re.match(rf"({SCHEDULER}|{WATCHDOG})\t", line)]
    return "\n".join(found) or "Planification arrêtée."
