"""Choix des sauvegardes : ordre, détection des défauts et motifs de rejet."""

import datetime as dt
import gzip
import io
import json
import tarfile

import pytest

from phoenix_dr import selection
from phoenix_dr.config import PhoenixError

NOW = dt.datetime(2026, 12, 29, 20, 0, tzinfo=dt.UTC)


def archive(name="fichier", size=5000) -> bytes:
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as tar:
        info = tarfile.TarInfo(name)
        info.size = size
        tar.addfile(info, io.BytesIO(bytes(index * 7 % 251 for index in range(size))))
    return raw.getvalue()


class FakeS3:
    def __init__(self, objects: dict[str, bytes]):
        self.objects = objects

    def get_paginator(self, _name):
        return self

    def paginate(self, Bucket, Prefix):  # noqa: N803 : noms imposés par boto3
        contents = [{"Key": key, "LastModified": NOW} for key in self.objects if key.startswith(Prefix)]
        return [{"Contents": contents}]

    def get_object(self, Bucket, Key):  # noqa: N803
        return {"Body": io.BytesIO(self.objects[Key])}


def base_backup(server, identifier, *, data=None, status="DONE", end="2026-12-29 19:00:00+00:00"):
    folder = f"postgres/{server}/base/{identifier}"
    info = f"status={status}\nbegin_wal=000000010000000000000003\nend_time={end}\n"
    return {f"{folder}/backup.info": info.encode(), f"{folder}/data.tar.gz": archive() if data is None else data}


def wals(server, *numbers):
    return {f"postgres/{server}/wals/0000000100000000/0000000100000000000000{n:02X}.gz": b"x" for n in numbers}


def files_backup(name, *, phase="Completed", volumes=("Completed",), tar=None):
    folder = f"velero/backups/{name}"
    status = {
        "phase": phase,
        "startTimestamp": f"2026-12-29T{name[-6:-4]}:00:00Z",
        "completionTimestamp": f"2026-12-29T{name[-6:-4]}:01:00Z",
        "expiration": "2999-01-01T00:00:00Z",
    }
    items = [
        {
            "metadata": {"annotations": {"velero.io/pvc-name": "forgejo-files"}},
            "spec": {"pod": {"namespace": "forgejo"}},
            "status": {"phase": item, "snapshotID": f"instantané-{name}"},
        }
        for item in volumes
    ]
    return {
        f"{folder}/velero-backup.json": json.dumps({"status": status}).encode(),
        f"{folder}/{name}.tar.gz": archive() if tar is None else tar,
        f"{folder}/{name}-podvolumebackups.json.gz": gzip.compress(json.dumps(items).encode()),
    }


def selector(objects):
    return selection.Selector(FakeS3(objects), "bucket", "", NOW)


def corrupted(body: bytes) -> bytes:
    middle = len(body) // 2
    return body[:middle] + bytes(value ^ 0xFF for value in body[middle : middle + 8]) + body[middle + 8 :]


def test_latest_database_backup_wins_across_servers():
    objects = base_backup("a", "20261228T020000") | wals("a", 3, 4)
    objects |= base_backup("b", "20261229T020000") | wals("b", 3, 4, 5)
    result = selector(objects).database()
    assert result["chosen"]["server"] == "b"
    assert result["chosen"]["missing_after"] is False
    assert result["rejected"] == []


@pytest.mark.parametrize(
    ("broken", "reason"),
    [
        ({"data": corrupted(archive())}, "archive illisible"),
        ({"data": archive()[:-20]}, "archive illisible"),
        ({"data": b""}, "archive"),
        ({"status": "FAILED"}, "état FAILED"),
        ({"end": "2026-12-29 21:00:00+00:00"}, "terminée après la panne"),
    ],
)
def test_unusable_database_backup_falls_back_and_says_why(broken, reason):
    objects = base_backup("a", "20261228T020000") | wals("a", 3)
    objects |= base_backup("a", "20261229T020000", **broken)
    result = selector(objects).database()
    assert result["chosen"]["backup_id"] == "20261228T020000"
    assert result["rejected"][0]["name"] == "a/20261229T020000"
    assert reason in result["rejected"][0]["reason"]


def test_database_backup_without_its_first_wal_is_rejected():
    objects = base_backup("a", "20261228T020000") | wals("a", 3)
    objects |= base_backup("b", "20261229T020000") | wals("b", 5, 6)
    result = selector(objects).database()
    assert result["chosen"]["server"] == "a"
    assert "journal de départ" in result["rejected"][0]["reason"]


def test_missing_wal_in_the_middle_is_flagged():
    result = selector(base_backup("a", "20261228T020000") | wals("a", 3, 4, 6)).database()
    assert result["chosen"]["missing_after"] is True


def test_no_usable_database_backup_is_an_error():
    with pytest.raises(PhoenixError, match="Aucune sauvegarde de la base"):
        selector({}).database()


def test_wal_numbering_crosses_log_files_and_timelines():
    assert (
        selection.segment_number("000000010000000100000000") == selection.segment_number("0000000200000000000000FF") + 1
    )


def test_files_candidates_are_sorted_and_recent_rejections_reported():
    objects = files_backup("fichiers-20261229150000", phase="Failed")
    objects |= files_backup("fichiers-20261229160000")
    objects |= files_backup("fichiers-20261229170000")
    objects |= files_backup("fichiers-20261229180000", volumes=("Completed", "Failed"))
    objects |= files_backup("fichiers-20261229190000", tar=corrupted(archive()))
    result = selector(objects).files()
    assert [item["name"][-6:-4] for item in result["candidates"]] == ["17", "16"]
    reasons = {item["name"][-6:-4]: item["reason"] for item in result["rejected"]}
    assert set(reasons) == {"19", "18"}, "l'échec plus ancien que la sauvegarde retenue est sans effet"
    assert "archive illisible" in reasons["19"]
    assert "copie des fichiers incomplète" in reasons["18"]


def test_files_backup_without_volume_copy_is_rejected():
    with pytest.raises(PhoenixError, match="copie des fichiers incomplète"):
        selector(files_backup("fichiers-20261229190000", volumes=())).files()


def test_files_candidate_names_the_snapshot_of_each_volume():
    chosen = selector(files_backup("fichiers-20261229190000")).files()["candidates"][0]
    assert chosen["volumes"] == [
        {"namespace": "forgejo", "claim": "forgejo-files", "snapshot": "instantané-fichiers-20261229190000"}
    ]
