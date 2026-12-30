"""Restauration des volumes : lecture seule stricte et ordre des étapes."""

import json
import types

import pytest

from phoenix_dr import kube, restore, runs, secrets
from phoenix_dr.config import FatalError, settings

VOLUME = {"namespace": "forgejo", "claim": "forgejo-files", "snapshot": "abc123"}
VAULT = {
    "s3_reader_access_key": "lecteur",
    "s3_reader_secret_key": "clé-lecteur",
    "s3_writer_access_key": "rédacteur",
    "s3_writer_secret_key": "clé-rédacteur",
    "velero_repository_password": "mot-de-passe",
    "s3_ca_cert": "autorité",
}


@pytest.fixture(autouse=True)
def vault(monkeypatch):
    monkeypatch.setattr(secrets, "recovery", lambda: VAULT)


def test_volume_is_read_with_the_reader_account_in_read_only_mode():
    # Sans « --readonly », Kopia écrit dans le dépôt dès 16 manifestes et la reprise devient impossible.
    secret, job = restore.job_manifests(VOLUME, "bucket", "essai/")
    container = job["spec"]["template"]["spec"]["containers"][0]
    assert "connect s3 --readonly" in container["command"][-1]
    assert secret["stringData"]["AWS_ACCESS_KEY_ID"] == "lecteur"
    assert secret["stringData"]["PREFIX"] == "essai/velero/kopia/forgejo/"
    assert "rédacteur" not in json.dumps([secret, job], ensure_ascii=False)
    assert "mot-de-passe" not in json.dumps(job), "les secrets restent dans l'objet Secret"


def test_aws_needs_neither_endpoint_nor_private_authority(monkeypatch):
    monkeypatch.setitem(settings(), "s3_endpoint", "")
    data = restore.job_manifests(VOLUME, "bucket", "")[0]["stringData"]
    assert not {"ENDPOINT", "CA"} & set(data)


def test_volumes_are_filled_before_the_application_is_restored(monkeypatch):
    steps = []
    selection = {"bucket": "b", "prefix": "", "files": {"candidates": [{"name": "s", "volumes": [VOLUME]}]}}
    monkeypatch.setattr(runs, "mark", lambda *_: None)
    monkeypatch.setattr(runs, "read", lambda *_: selection)
    monkeypatch.setattr(kube, "kubectl", lambda *_, **__: None)
    monkeypatch.setattr(kube, "wait_until", lambda *_: None)
    monkeypatch.setattr(restore, "restore_objects", lambda *arguments: steps.append(arguments[4]))
    monkeypatch.setattr(restore, "fill_volume", lambda _, volume, *__: steps.append(volume["snapshot"]))
    restore.restore_files("r", "c", "s")
    assert steps[0].startswith("--include-resources=persistentvolumes")
    assert steps[1] == "abc123"
    assert "pods" in steps[2] and steps[2].startswith("--exclude-resources=")


def test_unreadable_block_rejects_the_backup_with_its_reason(monkeypatch):
    monkeypatch.setattr(kube, "get", lambda *_: {"status": {"failed": 1}})
    monkeypatch.setattr(kube, "kubectl", lambda *_, **__: types.SimpleNamespace(stdout="bloc p12 illisible\n"))
    with pytest.raises(FatalError, match="bloc p12 illisible"):
        restore.fill_volume("c", VOLUME, "b", "")
