"""Restauration des objets Kubernetes par Velero et du contenu des volumes par Kopia.

Velero ouvre toujours le dépôt Kopia en écriture. Dès que 16 manifestes s'y sont accumulés, il
veut les regrouper, même pour une simple lecture : avec le compte de reprise, qui ne peut rien
écrire, aucune sauvegarde n'est alors restaurable. Kopia est donc appelé directement, en lecture
seule, avant que l'application ne démarre.
"""

import base64
import json
import re

from . import kube, runs, secrets
from .config import FatalError, run, settings

JOB = "restauration-fichiers"
VOLUMES = "persistentvolumes,persistentvolumeclaims"
CONNECT = """set -eu
kopia repository connect s3 --readonly --bucket="$BUCKET" --prefix="$PREFIX" --region="$REGION" \\
  ${ENDPOINT:+--endpoint="$ENDPOINT"} ${CA:+--root-ca-pem-base64="$CA"}
kopia snapshot restore "$SNAPSHOT" /restauration --no-ignore-permission-errors --no-progress
"""


def job_manifests(volume: dict, bucket: str, prefix: str) -> list[dict]:
    """Secret et tâche qui remplissent un volume ; tous deux sont supprimés après usage."""
    values, vault, namespace = settings(), secrets.recovery(), volume["namespace"]
    environment = {
        "AWS_ACCESS_KEY_ID": vault["s3_reader_access_key"],
        "AWS_SECRET_ACCESS_KEY": vault["s3_reader_secret_key"],
        "KOPIA_PASSWORD": vault["velero_repository_password"],
        "KOPIA_CHECK_FOR_UPDATES": "false",
        "BUCKET": bucket,
        "PREFIX": f"{prefix}velero/kopia/{namespace}/",
        "REGION": values["s3_region"],
        "SNAPSHOT": volume["snapshot"],
    }
    if endpoint := values["s3_endpoint"]:
        environment["ENDPOINT"] = endpoint.removeprefix("https://")
        environment["CA"] = base64.b64encode(vault["s3_ca_cert"].encode()).decode()
    metadata = {"name": JOB, "namespace": namespace}
    container = {
        "name": "kopia",
        "image": values["kopia_image"],
        "command": ["sh", "-c", CONNECT],
        "envFrom": [{"secretRef": {"name": JOB}}],
        "volumeMounts": [{"name": "volume", "mountPath": "/restauration"}],
        "securityContext": {
            "allowPrivilegeEscalation": False,
            # Nécessaires pour rendre à chaque fichier son propriétaire et ses droits.
            "capabilities": {"drop": ["ALL"], "add": ["CHOWN", "DAC_OVERRIDE", "FOWNER"]},
        },
    }
    pod = {
        "restartPolicy": "Never",
        "automountServiceAccountToken": False,
        "securityContext": {"runAsUser": 0, "seccompProfile": {"type": "RuntimeDefault"}},
        "containers": [container],
        "volumes": [{"name": "volume", "persistentVolumeClaim": {"claimName": volume["claim"]}}],
    }
    return [
        {"apiVersion": "v1", "kind": "Secret", "metadata": metadata, "stringData": environment},
        {
            "apiVersion": "batch/v1",
            "kind": "Job",
            "metadata": metadata,
            "spec": {"backoffLimit": 0, "template": {"spec": pod}},
        },
    ]


def fill_volume(cluster: str, volume: dict, bucket: str, prefix: str) -> None:
    """Remplit un volume depuis son instantané ; la moindre donnée illisible est une erreur."""
    namespace, claim = volume["namespace"], volume["claim"]
    manifests = {"apiVersion": "v1", "kind": "List", "items": job_manifests(volume, bucket, prefix)}
    kube.kubectl(cluster, "apply", "-f", "-", stdin=json.dumps(manifests))

    def finished():
        status = kube.get(cluster, f"job/{JOB}", "-n", namespace).get("status", {})
        if status.get("failed"):
            log = kube.kubectl(cluster, "logs", f"job/{JOB}", "-n", namespace, "--tail=5", check=False).stdout
            raise FatalError(f"copie des fichiers impossible ({claim}) : {' '.join(log.split())[-300:]}")
        return status.get("succeeded")

    kube.wait_until(f"copie des fichiers dans {claim}", finished, 900)
    # La tâche doit avoir disparu, et ses secrets avec elle, avant que l'application n'utilise le volume.
    kube.kubectl(cluster, "delete", f"job/{JOB}", f"secret/{JOB}", "-n", namespace, "--timeout=60s")


def velero_errors(cluster: str, run_id: str, restore: str) -> str:
    """Garde le journal de Velero avec l'exécution et en extrait les erreurs de cette restauration."""
    log = kube.kubectl(cluster, "logs", "deployment/velero", "-n", "velero", "--tail=-1", check=False).stdout
    (runs.folder(run_id) / f"velero-{restore}.log").write_text(log, encoding="utf-8")
    lines = [line for line in log.splitlines() if "level=error" in line and restore in line]
    found = [re.search(r'(?:error|msg)="((?:[^"\\]|\\.)*)"', line) for line in lines]
    return " | ".join(dict.fromkeys(match.group(1) for match in found if match))[:400]


def restore_objects(run_id: str, cluster: str, name: str, backup: str, *options: str) -> None:
    velero = ["velero", "--kubeconfig", str(kube.kubeconfig(cluster)), "restore", "create", name]
    run([*velero, "--from-backup", backup, *options])

    def finished():
        status = kube.get(cluster, f"restores.velero.io/{name}", "-n", "velero").get("status", {})
        if status.get("phase") in ("Failed", "PartiallyFailed", "FailedValidation"):
            detail = (
                velero_errors(cluster, run_id, name)
                or status.get("failureReason")
                or status.get("validationErrors")
                or f"{status.get('errors')} erreur(s)"
            )
            raise FatalError(f"restauration {status['phase']} : {detail}")
        return status.get("phase") == "Completed"

    kube.wait_until(f"restauration {name}", finished, 300)


def restore_files(run_id: str, cluster: str, backup: str) -> None:
    """Restaure les volumes, leur contenu, puis les autres objets ; échoue dès la première erreur."""
    runs.mark(run_id, f"restauration des fichiers ({backup})")
    selection = runs.read(run_id, "selection")
    volumes = next(item["volumes"] for item in selection["files"]["candidates"] if item["name"] == backup)
    kube.kubectl(cluster, "rollout", "status", "deployment/velero", "-n", "velero", "--timeout=240s")
    kube.wait_until(
        f"sauvegarde {backup} visible par Velero",
        lambda: kube.get(cluster, f"backups.velero.io/{backup}", "-n", "velero"),
        120,
    )
    name = f"{backup}-{run_id}"
    restore_objects(run_id, cluster, f"{name}-volumes", backup, f"--include-resources={VOLUMES}")
    for volume in volumes:
        fill_volume(cluster, volume, selection["bucket"], selection["prefix"])
    # Les pods ne sont pas restaurés : leur Deployment les recrée, une fois les volumes remplis.
    excluded = f"--exclude-resources={VOLUMES},pods,replicasets.apps"
    restore_objects(run_id, cluster, name, backup, excluded, "--preserve-nodeports")
