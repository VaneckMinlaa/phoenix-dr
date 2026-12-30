"""Accès aux clusters k3d, à la base et à l'application."""

import json
import pathlib
import re
import time

from . import runs
from .config import STATE, FatalError, PhoenixError, iso, run, settings, utcnow


def clusters() -> list[str]:
    """Clusters de phoenix-dr. Les autres clusters k3d du poste sont ignorés."""
    ours = {settings()[key] for key in ("primary_cluster", "recovery_cluster", "drill_cluster")}
    found = json.loads(run(["k3d", "cluster", "list", "--output", "json"]).stdout)
    return sorted(ours & {item["name"] for item in found})


def active_cluster() -> str:
    found = [name for name in clusters() if name != settings()["drill_cluster"]]
    if len(found) != 1:
        raise PhoenixError(f"Un cluster actif attendu, trouvé : {', '.join(found) or 'aucun'}.")
    return found[0]


def kubeconfig(cluster: str) -> pathlib.Path:
    return STATE / "kube" / f"{cluster}.yml"


def write_kubeconfig(cluster: str) -> None:
    text = run(["k3d", "kubeconfig", "get", cluster]).stdout
    path = kubeconfig(cluster)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(re.sub(r"server: \S+", f"server: https://k3d-{cluster}-server-0:6443", text), encoding="utf-8")
    path.chmod(0o600)


def delete_cluster(cluster: str) -> None:
    if cluster not in clusters():
        raise PhoenixError(f"{cluster} n'est pas un cluster de phoenix-dr.")
    run(["k3d", "cluster", "delete", cluster])
    kubeconfig(cluster).unlink(missing_ok=True)


def kubectl(cluster: str, *arguments: str, stdin: str | None = None, check: bool = True):
    if not kubeconfig(cluster).exists():  # cluster créé depuis un autre dossier de travail
        write_kubeconfig(cluster)
    return run(["kubectl", "--kubeconfig", str(kubeconfig(cluster)), *arguments], stdin=stdin, check=check)


def get(cluster: str, *arguments: str) -> dict:
    return json.loads(kubectl(cluster, "get", *arguments, "--output=json").stdout)


def database_exec(cluster: str, *command: str, database: str | None = None, stdin: str | None = None) -> str:
    name, namespace = database or settings()["db_cluster"], settings()["db_namespace"]
    pods = get(cluster, "pods", "-n", namespace, "-l", f"cnpg.io/cluster={name},cnpg.io/instanceRole=primary")
    if not pods["items"]:
        raise PhoenixError(f"Aucune instance primaire pour la base {name}.")
    pod = pods["items"][0]["metadata"]["name"]
    return kubectl(cluster, "exec", "-i", "-n", namespace, pod, "-c", "postgres", "--", *command, stdin=stdin).stdout


def sql(cluster: str, query: str, database: str | None = None) -> list[list[str]]:
    psql = ["psql", "-U", "postgres", "-d", "forgejo", "-qAtX", "-F", "\t", "-v", "ON_ERROR_STOP=1", "-c", query]
    return [line.split("\t") for line in database_exec(cluster, *psql, database=database).splitlines()]


def wait_until(description: str, probe, timeout: float, pause: float = 1.0):
    """Répète « probe » jusqu'à un résultat vrai ; une exception attendue compte comme un non."""
    deadline, last = time.monotonic() + timeout, ""
    while time.monotonic() < deadline:
        try:
            if result := probe():
                return result
        except FatalError:
            raise
        except PhoenixError as error:
            last = f" Dernière erreur : {error}"
        time.sleep(pause)
    raise PhoenixError(f"Délai dépassé ({timeout:.0f} s) : {description}.{last}")


def back_up_now(cluster: str) -> dict:
    """Lance une sauvegarde de la base et des fichiers, puis attend les deux."""
    stamp, namespace = utcnow().strftime("%Y%m%d%H%M%S"), settings()["db_namespace"]
    manifest = {
        "apiVersion": "postgresql.cnpg.io/v1",
        "kind": "Backup",
        "metadata": {"name": f"manuelle-{stamp}", "namespace": namespace},
        "spec": {
            "cluster": {"name": settings()["db_cluster"]},
            "method": "plugin",
            "pluginConfiguration": {"name": "barman-cloud.cloudnative-pg.io"},
        },
    }

    def location_ready():
        location = get(cluster, "backupstoragelocations.velero.io/default", "-n", "velero")
        return location["spec"]["accessMode"] == "ReadWrite" and location["status"].get("phase") == "Available"

    wait_until("stockage ouvert en écriture pour Velero", location_ready, 120)
    kubectl(cluster, "apply", "-f", "-", stdin=json.dumps(manifest))
    files = f"fichiers-{stamp}"
    command = ["velero", "--kubeconfig", str(kubeconfig(cluster)), "backup", "create", files]
    run([*command, "--from-schedule", "fichiers"])

    def finished(resource: str, name: str, space: str, done: str, running: set[str]):
        phase = get(cluster, f"{resource}/{name}", "-n", space).get("status", {}).get("phase", "")
        if phase == done:
            return True
        if phase.lower() not in running:
            raise FatalError(f"Sauvegarde {name} en échec : {phase}")
        return False

    running = {"", "new", "inprogress", "queued", "readytostart", "finalizing", "waitingforpluginoperations"}
    wait_until("sauvegarde des fichiers", lambda: finished(
        "backups.velero.io", files, "velero", "Completed", running), 900)  # fmt: skip
    wait_until("sauvegarde de la base", lambda: finished(
        "backups.postgresql.cnpg.io", manifest["metadata"]["name"], namespace, "completed",
        {"", "pending", "started", "running", "finalizing", "walarchivingfailing"}), 900)  # fmt: skip
    return {"files": files, "database": manifest["metadata"]["name"]}


def velero_errors(cluster: str, run_id: str, restore: str) -> str:
    """Garde le journal de Velero avec l'exécution et en extrait les erreurs de cette restauration."""
    log = kubectl(cluster, "logs", "deployment/velero", "-n", "velero", "--tail=-1", check=False).stdout
    (runs.folder(run_id) / f"velero-{restore}.log").write_text(log, encoding="utf-8")
    lines = [line for line in log.splitlines() if "level=error" in line and restore in line]
    found = [re.search(r'(?:error|msg)="((?:[^"\\]|\\.)*)"', line) for line in lines]
    return " | ".join(dict.fromkeys(match.group(1) for match in found if match))[:400]


def restore_files(run_id: str, cluster: str, backup: str) -> None:
    """Restaure les objets et les fichiers d'une sauvegarde Velero ; échoue dès la première erreur."""
    runs.mark(run_id, f"restauration des fichiers ({backup})")
    for kind in ("deployment/velero", "daemonset/node-agent"):
        kubectl(cluster, "rollout", "status", kind, "-n", "velero", "--timeout=240s")
    wait_until(
        f"sauvegarde {backup} visible par Velero",
        lambda: get(cluster, f"backups.velero.io/{backup}", "-n", "velero"),
        120,
    )
    name = f"{backup}-{run_id}"
    velero = ["velero", "--kubeconfig", str(kubeconfig(cluster))]
    run([*velero, "restore", "create", name, "--from-backup", backup, "--preserve-nodeports"])

    def finished():
        volumes = get(cluster, "podvolumerestores.velero.io", "-n", "velero", "-l", f"velero.io/restore-name={name}")
        for item in volumes["items"]:
            if item.get("status", {}).get("phase") in ("Failed", "Canceled"):
                raise FatalError(
                    f"copie des fichiers impossible : {item['status'].get('message', 'sans détail')[:300]}"
                )
        status = get(cluster, f"restores.velero.io/{name}", "-n", "velero").get("status", {})
        if status.get("phase") in ("Failed", "PartiallyFailed", "FailedValidation"):
            detail = (
                velero_errors(cluster, run_id, name)
                or status.get("failureReason")
                or status.get("validationErrors")
                or f"{status.get('errors')} erreur(s)"
            )
            raise FatalError(f"restauration {status['phase']} : {detail}")
        return status.get("phase") == "Completed"

    wait_until("restauration des fichiers", finished, 900)


def simulate_outage(cluster: str) -> dict:
    """Coupe le cluster sans arrêt propre, puis détruit ses données. L'instant est relevé juste avant."""
    if cluster not in clusters():
        raise PhoenixError(f"{cluster} n'est pas un cluster de phoenix-dr.")
    event = {"cluster": cluster, "at": iso(utcnow())}
    run(["docker", "kill", f"k3d-{cluster}-server-0"])
    delete_cluster(cluster)
    return event
