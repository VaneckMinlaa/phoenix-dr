"""Choix des sauvegardes utilisables, de la plus récente à la plus ancienne.

Chaque sauvegarde écartée l'est avec un motif, repris dans le rapport (EF-08).
"""

import datetime as dt
import gzip
import json
import re
import tarfile
import zlib

from botocore.exceptions import ClientError

from . import storage
from .config import PhoenixError, iso, parse_time, settings, utcnow

SEGMENT = re.compile(r"/wals/[0-9A-F]{16}/([0-9A-F]{24})(?:\.\w+)?$")
SEGMENTS_PER_LOG = 256  # segments de 16 Mio


class Unusable(Exception):
    """Sauvegarde inutilisable, avec son motif."""


def parse_backup_info(text: str) -> dict:
    """Lit le fichier backup.info de Barman (lignes clé=valeur)."""
    pairs = (line.split("=", 1) for line in text.splitlines() if "=" in line)
    return {key.strip(): value.strip() for key, value in pairs}


def segment_number(name: str) -> int:
    """Position d'un segment WAL, indépendante de la ligne de temps."""
    return int(name[8:16], 16) * SEGMENTS_PER_LOG + int(name[16:24], 16)


def wal_continuity(segments: list[str], begin: str) -> dict:
    """Dernier segment atteignable sans trou depuis le début de la sauvegarde."""
    numbers = {segment_number(name) for name in segments if segment_number(name) >= segment_number(begin)}
    current = segment_number(begin)
    if current not in numbers:
        raise Unusable(f"journal de départ {begin} absent")
    while current + 1 in numbers:
        current += 1
    return {"segments": len(numbers), "missing_after": max(numbers) > current}


def _drain(stream) -> None:
    while stream.read(1 << 20):
        pass


def check_archive(body) -> list[str]:
    """Lit une archive .tar.gz en entier : la moindre corruption lève Unusable."""
    try:
        with gzip.GzipFile(fileobj=body) as plain:
            with tarfile.open(fileobj=plain, mode="r|") as archive:
                names = [member.name for member in archive]
            _drain(plain)  # atteint la fin du flux, donc la somme de contrôle gzip
    except (OSError, EOFError, zlib.error, tarfile.TarError) as error:
        raise Unusable(f"archive illisible ({error})") from error
    if not names:
        raise Unusable("archive vide")
    return names


def volume_source(item: dict) -> dict:
    """Relie un volume à l'instantané Kopia qui contient ses fichiers."""
    try:
        return {
            "namespace": item["spec"]["pod"]["namespace"],
            "claim": item["metadata"]["annotations"]["velero.io/pvc-name"],
            "snapshot": item["status"]["snapshotID"],
        }
    except KeyError as missing:
        raise Unusable(f"description d'un volume incomplète ({missing})") from missing


class Selector:
    def __init__(self, s3, bucket: str, prefix: str, limit: dt.datetime):
        self.s3, self.bucket, self.prefix, self.limit = s3, bucket, prefix, limit
        self.objects = {item["Key"]: item for item in storage.list_objects(s3, bucket, prefix)}

    def _body(self, key: str):
        if key not in self.objects:
            raise Unusable(f"objet absent : {key.rsplit('/', 1)[-1]}")
        try:
            return self.s3.get_object(Bucket=self.bucket, Key=key)["Body"]
        except ClientError as error:
            raise Unusable(f"objet illisible : {key.rsplit('/', 1)[-1]} ({error})") from error

    def _json(self, key: str):
        raw = self._body(key).read()
        try:
            return json.loads(gzip.decompress(raw) if key.endswith(".gz") else raw)
        except (OSError, EOFError, ValueError, zlib.error) as error:
            raise Unusable(f"contenu illisible : {key.rsplit('/', 1)[-1]}") from error

    # Base de données

    def _check_database(self, server: str, backup: str) -> dict:
        base = f"{self.prefix}postgres/{server}/base/{backup}/"
        info = parse_backup_info(self._body(base + "backup.info").read().decode("utf-8", "replace"))
        if info.get("status") != "DONE":
            raise Unusable(f"état {info.get('status', 'inconnu')}")
        end = parse_time(info["end_time"].strip("'\"")) if "end_time" in info else None
        if end is None or end > self.limit:
            raise Unusable("terminée après la panne")
        archives = [key for key in self.objects if key.startswith(base) and key.endswith(".tar.gz")]
        if not archives:
            raise Unusable("données absentes")
        for key in archives:
            check_archive(self._body(key))
        wals = f"{self.prefix}postgres/{server}/wals/"
        segments = [m.group(1) for key in self.objects if key.startswith(wals) and (m := SEGMENT.search(key))]
        return {"server": server, "backup_id": backup, "end_time": iso(end)} | wal_continuity(
            segments, info["begin_wal"]
        )

    def database(self) -> dict:
        pattern = re.compile(re.escape(self.prefix) + r"postgres/([^/]+)/base/([^/]+)/")
        # L'identifiant d'une sauvegarde Barman est sa date : il donne l'ordre, tous serveurs confondus.
        found = sorted({m.groups() for key in self.objects if (m := pattern.match(key))}, key=lambda x: x[1])
        rejected = []
        for server, backup in reversed(found):
            try:
                return {"chosen": self._check_database(server, backup), "rejected": rejected}
            except Unusable as reason:
                rejected.append({"name": f"{server}/{backup}", "reason": str(reason)})
        raise PhoenixError(f"Aucune sauvegarde de la base n'est utilisable : {rejected or 'aucune trouvée'}")

    # Fichiers et objets Kubernetes

    def _check_files(self, name: str) -> dict:
        base = f"{self.prefix}velero/backups/{name}/"
        backup = self._json(base + "velero-backup.json")
        status = backup.get("status", {})
        if status.get("phase") != "Completed":
            raise Unusable(f"état {status.get('phase', 'inconnu')}")
        if parse_time(status["completionTimestamp"]) > self.limit:
            raise Unusable("terminée après la panne")
        if status.get("expiration") and parse_time(status["expiration"]) < utcnow():
            raise Unusable("expirée")
        check_archive(self._body(f"{base}{name}.tar.gz"))
        volumes = self._json(f"{base}{name}-podvolumebackups.json.gz") or []
        if not volumes or any(item.get("status", {}).get("phase") != "Completed" for item in volumes):
            raise Unusable("copie des fichiers incomplète")
        return {
            "name": name,
            "start_time": iso(parse_time(status["startTimestamp"])),
            "volumes": [volume_source(item) for item in volumes],
        }

    def files(self) -> dict:
        pattern = re.compile(re.escape(self.prefix) + r"velero/backups/([^/]+)/")
        names = {m.group(1) for key in self.objects if (m := pattern.match(key))}

        def created(name: str) -> str:
            # Les noms finissent par leur date ; à défaut, celle du dernier objet écrit.
            if re.search(r"\d{14}$", name):
                return name[-14:]
            dates = [item["LastModified"] for key, item in self.objects.items() if f"/backups/{name}/" in key]
            return f"{max(dates):%Y%m%d%H%M%S}"

        def check(name: str):
            try:
                return self._check_files(name)
            except Unusable as reason:
                return {"name": name, "reason": str(reason)}

        ordered = sorted(names, key=created, reverse=True)
        results = storage.parallel(check, ordered)
        candidates = [item for item in results if "reason" not in item]
        if not candidates:
            raise PhoenixError(f"Aucune sauvegarde des fichiers n'est utilisable : {results or 'aucune trouvée'}")
        candidates.sort(key=lambda item: item["start_time"], reverse=True)
        # Seules les sauvegardes écartées plus récentes que celle retenue changent le résultat.
        position = [item["name"] for item in results].index(candidates[0]["name"])
        rejected = [item for item in results[:position] if "reason" in item]
        return {"candidates": candidates[:5], "rejected": rejected}


def select(limit: dt.datetime) -> dict:
    values = settings()
    bucket = values["sandbox_bucket"] if values["backup_prefix"] else values["backup_bucket"]
    selector = Selector(storage.client("reader"), bucket, values["backup_prefix"], limit)
    return {"bucket": bucket, "prefix": values["backup_prefix"]} | {
        "database": selector.database(),
        "files": selector.files(),
    }
