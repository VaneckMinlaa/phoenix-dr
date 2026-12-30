"""Règles des playbooks qu'une exécution avec une seule sauvegarde ne révèle pas."""

import pathlib

import yaml

ANSIBLE = pathlib.Path(__file__).resolve().parents[1] / "ansible"


def read(path: str):
    return yaml.safe_load((ANSIBLE / path).read_text(encoding="utf-8"))


def test_fallback_stops_after_the_first_verified_restore():
    # Ansible évalue le « when » d'une boucle d'inclusion pour tous les tours avant le premier :
    # la condition doit donc être dans le rôle, sinon une sauvegarde plus ancienne écrase la bonne.
    loop = next(task for task in read("playbooks/recover.yml")[0]["tasks"] if "loop" in task)
    assert "when" not in loop
    assert "files_restore_done" in read("roles/files_restore/tasks/main.yml")[0]["when"]


def test_recovery_never_loads_the_storage_administrator_vault():
    for name in ("recover", "install", "pitr"):
        assert not any("storage-admin" in path for path in read(f"playbooks/{name}.yml")[0]["vars_files"])
