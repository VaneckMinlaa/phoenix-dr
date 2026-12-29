"""Contrôles d'intégrité après restauration et calcul du RPO (EF-06)."""

import datetime as dt
import hashlib
import json

from . import kube, runs, storage
from .config import PhoenixError, iso, parse_time, settings, utcnow
from .forgejo import Forgejo, clone, describe


def latest_reference(selection: dict, limit: dt.datetime) -> dict:
    s3, bucket = storage.client("reader"), selection["bucket"]
    objects = storage.list_objects(s3, bucket, f"{selection['prefix']}reference/")
    found = [item["Key"] for item in objects if item["Key"].rsplit("/", 1)[-1][:14] <= f"{limit:%Y%m%d%H%M%S}"]
    if not found:
        raise PhoenixError("Aucune référence d'intégrité dans le stockage.")
    return json.loads(s3.get_object(Bucket=bucket, Key=max(found))["Body"].read())


def compare(expected: dict, actual: dict) -> list[str]:
    """Écarts entre un dépôt de référence et son état restauré."""
    problems = []
    if actual["head"] != expected["head"]:
        problems.append("dernier commit différent")
    for kind, label in (("files", "fichier"), ("attachments", "pièce jointe")):
        for name, digest in expected[kind].items():
            if actual[kind].get(name) != digest:
                problems.append(f"{label} absent ou modifié : {name}")
    if actual["issues"] != expected["issues"]:
        problems.append(f"{actual['issues']} tickets au lieu de {expected['issues']}")
    return problems


def check_witness_files(listing: str) -> tuple[list[tuple[int, dt.datetime]], list[str]]:
    """Lit « nom, contenu, empreinte » par ligne et contrôle empreintes et numérotation."""
    records, problems = [], []
    for line in listing.splitlines():
        name, content, digest = (line.split("\t") + ["", ""])[:3]
        if hashlib.sha256(content.encode()).hexdigest() != digest:
            problems.append(f"{name} : somme de contrôle incorrecte")
            continue
        number, moment = content.split(" ")
        records.append((int(number), parse_time(moment)))
    records.sort()
    numbers = [number for number, _ in records]
    if numbers and numbers != list(range(numbers[0], numbers[0] + len(numbers))):
        problems.append("numérotation des fichiers témoins discontinue")
    return records, problems


def last_before(moments: list[dt.datetime], limit: dt.datetime) -> dt.datetime | None:
    """Dernier repère antérieur à la panne : ceux écrits après la reprise ne comptent pas."""
    return max((moment for moment in moments if moment <= limit), default=None)


class Checks:
    def __init__(self):
        self.results, self.warnings = [], []

    def add(self, name: str, problems: list[str], detail: str) -> None:
        self.results.append({"name": name, "ok": not problems, "detail": "; ".join(problems[:5]) or detail})

    def attempt(self, name: str, action) -> None:
        """Une erreur pendant un contrôle est un contrôle échoué, jamais un contrôle oublié."""
        try:
            problems, detail = action()
        except (PhoenixError, KeyError, ValueError) as error:
            problems, detail = [str(error)[:300]], ""
        self.add(name, problems, detail)


def verify(cluster: str, selection: dict, outage: dt.datetime, files_from: dt.datetime) -> dict:
    api, checks, measures = Forgejo(cluster), Checks(), {}
    kube.wait_until("réponse de Forgejo", api.healthy, 120)
    reference = latest_reference(selection, outage)

    def accounts():
        users = api.count("/admin/users")
        missing = users < reference["users"]
        return [f"{users} comptes au lieu de {reference['users']}"] if missing else [], f"{users} comptes"

    def repositories():
        def inspect(item):
            name, expected = item
            try:
                return [f"{name} : {problem}" for problem in compare(expected, describe(api, name))]
            except PhoenixError as error:
                return [f"{name} : {error}"]

        problems = sum(storage.parallel(inspect, reference["repositories"].items()), [])
        files = sum(len(item["files"]) + len(item["attachments"]) for item in reference["repositories"].values())
        return problems, f"{len(reference['repositories'])} dépôts clonés, {files} empreintes identiques"

    def consistency():
        """Dépôts connus de la base mais absents des fichiers, à cause du décalage entre les deux."""
        rows = kube.sql(cluster, "SELECT owner_name || '/' || name, created_unix FROM repository ORDER BY id")
        others = [(name, int(created)) for name, created in rows if name not in reference["repositories"]]

        def inspect(item):
            name, created = item
            try:
                clone(api, name)
                return None
            except PhoenixError:
                return name, dt.datetime.fromtimestamp(created, dt.UTC) > files_from

        broken = [item for item in storage.parallel(inspect, others) if item]
        expected = [name for name, recent in broken if recent]
        if expected:
            checks.warnings.append(f"Créés après la dernière sauvegarde des fichiers, sans contenu : {expected}")
        problems = [f"{name} illisible alors qu'il était sauvegardé" for name, recent in broken if not recent]
        return problems, f"{len(rows)} dépôts en base, {len(expected)} créés après la sauvegarde des fichiers"

    def witness_database():
        rows = kube.sql(cluster, "SELECT count(*), min(numero), max(numero) FROM temoin.enregistrements")
        count, first, last = (int(value) for value in rows[0])
        query = f"SELECT max(ecrit_le) FROM temoin.enregistrements WHERE ecrit_le <= '{outage.isoformat()}'"  # noqa: S608
        measures["last_record"] = parse_time(kube.sql(cluster, query)[0][0])
        return [] if last - first + 1 == count else ["numérotation discontinue"], f"{count} enregistrements continus"

    def witness_files():
        script = (
            "cd /var/lib/gitea/temoin && for f in *.txt; do "
            '{ read -r a; read -r b; } <"$f"; printf "%s\\t%s\\t%s\\n" "$f" "$a" "$b"; done'
        )
        namespace = settings()["app_namespace"]
        command = ["exec", "-n", namespace, "deployment/forgejo", "-c", "temoin", "--", "bash", "-c", script]
        records, problems = check_witness_files(kube.kubectl(cluster, *command).stdout)
        measures["last_file"] = last_before([moment for _, moment in records], outage)
        if measures["last_file"] is None:
            problems.append("aucun fichier témoin antérieur à la panne")
        return problems, f"{len(records)} fichiers témoins continus et intacts"

    for name, action in (
        ("Comptes restaurés", accounts),
        ("Dépôts, tickets et pièces jointes", repositories),
        ("Cohérence entre la base et les fichiers", consistency),
        ("Continuité des données en base", witness_database),
        ("Continuité des fichiers", witness_files),
    ):
        checks.attempt(name, action)
    checks.add("Réponse de l'application après les contrôles", [] if api.healthy() else ["pas de réponse"], "correcte")

    def seconds(moment):
        return round((outage - moment).total_seconds()) if moment else None

    record, file = measures.get("last_record"), measures.get("last_file")
    return {
        "checks": checks.results,
        "warnings": checks.warnings,
        "ok": all(item["ok"] for item in checks.results),
        "restored_at": iso(utcnow()),
        "last_record": record and iso(record),
        "last_file": file and iso(file),
        "rpo_database": seconds(record),
        "rpo_files": seconds(file),
        "gap": round(abs((record - file).total_seconds())) if record and file else None,
    }


def verify_run(run_id: str, cluster: str, backup: str) -> None:
    runs.mark(run_id, "contrôles d'intégrité")
    meta, selection = runs.read(run_id, "meta"), runs.read(run_id, "selection")
    used = next(item for item in selection["files"]["candidates"] if item["name"] == backup)
    result = verify(cluster, selection, parse_time(meta["outage_at"]), parse_time(used["start_time"]))
    runs.write(run_id, "verify", result | {"files_backup": backup})
    runs.mark(run_id, "service rétabli" if result["ok"] else "contrôles en échec")
    if not result["ok"]:
        failed = [f"{item['name']} ({item['detail']})" for item in result["checks"] if not item["ok"]]
        raise PhoenixError("Contrôles en échec : " + " ; ".join(failed))
