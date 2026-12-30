"""Accès au stockage S3 : clients par rôle, droits, copie d'essai et retour arrière."""

import concurrent.futures
import datetime as dt
import functools
import json
import tempfile

import boto3
import requests
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.config import Config
from botocore.credentials import Credentials
from botocore.exceptions import ClientError

from . import secrets
from .config import PhoenixError, settings

WORKERS = 16


@functools.cache
def ca_bundle() -> str | bool:
    """Chemin de l'autorité privée ; True (autorités publiques) pour AWS."""
    if not settings()["s3_endpoint"]:
        return True
    with tempfile.NamedTemporaryFile("w", suffix=".crt", delete=False) as handle:
        handle.write(secrets.recovery()["s3_ca_cert"])
    return handle.name


def client(role: str):
    """Client S3 du rôle « reader », « writer » ou « admin »."""
    vault = secrets.storage_admin() if role == "admin" else secrets.recovery()
    return boto3.client(
        "s3",
        endpoint_url=settings()["s3_endpoint"] or None,
        region_name=settings()["s3_region"],
        aws_access_key_id=vault[f"s3_{role}_access_key"],
        aws_secret_access_key=vault[f"s3_{role}_secret_key"],
        verify=ca_bundle(),
        config=Config(max_pool_connections=WORKERS, retries={"max_attempts": 4, "mode": "standard"}),
    )


def parallel(function, items) -> list:
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        return list(pool.map(function, items))


def list_objects(s3, bucket: str, prefix: str = "") -> list[dict]:
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix)
    return [item for page in pages for item in page.get("Contents", [])]


def list_versions(s3, bucket: str, prefix: str = "") -> list[dict]:
    """Versions et marqueurs de suppression, avec la clé « Deleted » pour les distinguer."""
    found = []
    for page in s3.get_paginator("list_object_versions").paginate(Bucket=bucket, Prefix=prefix):
        found += [{**item, "Deleted": False} for item in page.get("Versions", [])]
        found += [{**item, "Deleted": True} for item in page.get("DeleteMarkers", [])]
    return found


def configure_local_access(policies: dict[str, dict]) -> None:
    """Crée les comptes d'écriture et de lecture dans RustFS (équivalent des utilisateurs IAM)."""
    admin, vault = secrets.storage_admin(), secrets.recovery()
    credentials = Credentials(admin["s3_admin_access_key"], admin["s3_admin_secret_key"])
    verify = ca_bundle()

    def call(path: str, params: dict, body: dict | None = None) -> None:
        request = AWSRequest(
            method="PUT",
            url=f"{settings()['s3_endpoint']}/rustfs/admin/v3/{path}",
            params=params,
            data=json.dumps(body) if body is not None else "",
            headers={"X-Amz-Content-SHA256": "UNSIGNED-PAYLOAD"},
        )
        SigV4Auth(credentials, "s3", settings()["s3_region"]).add_auth(request)
        ready = request.prepare()
        answer = requests.put(ready.url, data=ready.body, headers=dict(ready.headers), verify=verify, timeout=20)
        if not answer.ok:
            raise PhoenixError(f"RustFS a refusé {path} : {answer.status_code} {answer.text[:200]}")

    for role, policy in policies.items():
        user = vault[f"s3_{role}_access_key"]
        call("add-canned-policy", {"name": user}, policy)
        call("add-user", {"accessKey": user}, {"secretKey": vault[f"s3_{role}_secret_key"], "status": "enabled"})
        call("set-user-or-group-policy", {"policyName": user, "userOrGroup": user, "isGroup": "false"})


def copy_to_sandbox(prefix: str) -> int:
    """Copie les sauvegardes actuelles dans le bucket d'essai, sous un préfixe dédié."""
    s3, source, target = client("writer"), settings()["backup_bucket"], settings()["sandbox_bucket"]
    items = list_objects(s3, source)

    def copy(item):
        s3.copy_object(Bucket=target, Key=prefix + item["Key"], CopySource={"Bucket": source, "Key": item["Key"]})

    parallel(copy, items)
    return len(items)


def plan_rewind(versions: list[dict], moment: dt.datetime) -> list[tuple[str, str, str]]:
    """Actions qui remettent chaque clé dans son état à l'instant donné.

    Rend des triplets (action, clé, version) : « undelete » retire un marqueur de
    suppression, « restore » recopie une ancienne version. Les clés créées après
    l'instant sont laissées en place : elles peuvent être légitimes.
    """
    by_key: dict[str, list[dict]] = {}
    for version in versions:
        by_key.setdefault(version["Key"], []).append(version)

    actions = []
    for key, history in sorted(by_key.items()):
        history.sort(key=lambda item: (item["LastModified"], item["IsLatest"]), reverse=True)
        before = [item for item in history if item["LastModified"] <= moment]
        after = [item for item in history if item["LastModified"] > moment]
        if not before or not after or before[0]["Deleted"]:
            continue
        if all(item["Deleted"] for item in after):
            actions += [("undelete", key, item["VersionId"]) for item in after]
        else:
            actions.append(("restore", key, before[0]["VersionId"]))
    return actions


def rewind(moment: dt.datetime, *, only_deleted: bool = True) -> dict:
    """Annule les suppressions postérieures à l'instant donné (rôle administrateur).

    Par défaut, seules les clés actuellement supprimées sont traitées : les fichiers
    que les services de sauvegarde ont légitimement réécrits depuis ne reculent pas.
    """
    s3, bucket = client("admin"), settings()["backup_bucket"]
    versions = list_versions(s3, bucket)
    if only_deleted:
        gone = {item["Key"] for item in versions if item["IsLatest"] and item["Deleted"]}
        versions = [item for item in versions if item["Key"] in gone]
    actions = plan_rewind(versions, moment)

    def apply(action):
        kind, key, version = action
        if kind == "undelete":
            s3.delete_object(Bucket=bucket, Key=key, VersionId=version)
        else:
            source = {"Bucket": bucket, "Key": key, "VersionId": version}
            s3.copy_object(Bucket=bucket, Key=key, CopySource=source)

    parallel(apply, actions)
    return {kind: sum(1 for action in actions if action[0] == kind) for kind in ("undelete", "restore")}


def refused(call) -> str | None:
    """Rend le code de refus d'un appel S3, ou None s'il a été accepté."""
    try:
        answer = call()
    except ClientError as error:
        return error.response["Error"].get("Code", "Erreur")
    errors = answer.get("Errors") if isinstance(answer, dict) else None
    return errors[0]["Code"] if errors else None
