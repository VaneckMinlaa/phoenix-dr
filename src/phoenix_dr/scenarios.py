"""Sinistres simulés 1, 3, 4 et test des alertes. Le sinistre 2 est la perte totale (recover)."""

import datetime as dt
import json
import time

from . import kube, notify, report, runs, secrets, storage
from .config import REPORTS, PhoenixError, iso, run, settings, utcnow


class Evidence:
    """Étapes d'un sinistre, avec leur verdict, publiées comme preuve."""

    def __init__(self, code: str, title: str):
        self.code, self.title, self.started, self.steps = code, title, utcnow(), []

    def step(self, label: str, ok: bool, detail: str = "") -> None:
        self.steps.append({"step": label, "ok": bool(ok), "detail": detail})
        print(f"[{'ok' if ok else 'ÉCHEC'}] {label}{' : ' + detail if detail else ''}", flush=True)

    @property
    def ok(self) -> bool:
        return bool(self.steps) and all(item["ok"] for item in self.steps)

    def publish(self) -> bool:
        lines = [
            f"# {self.code} : {self.title}",
            "",
            f"**Résultat : {'RÉUSSITE' if self.ok else 'ÉCHEC'}**, le {iso(self.started)}",
            "",
            "| Étape | Résultat | Détail |",
            "| --- | --- | --- |",
            *[f"| {s['step']} | {'réussi' if s['ok'] else '**échoué**'} | {s['detail']} |" for s in self.steps],
        ]
        REPORTS.mkdir(exist_ok=True)
        path = REPORTS / f"{self.code.lower()}-{self.started:%Y%m%dt%H%M%S}.md"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\nPreuve : reports/{path.name}")
        return self.ok


def lost_table(table: str = "issue") -> bool:
    """Sinistre 1 : une table est supprimée, puis reprise dans la base restaurée à l'instant précédent."""
    evidence, cluster, side = Evidence("RC-01", "table supprimée par erreur"), kube.active_cluster(), "forgejo-db-pitr"
    fingerprint = f"SELECT count(*), coalesce(md5(string_agg(t::text, '|' ORDER BY id)), '') FROM {table} t"  # noqa: S608
    before = kube.sql(cluster, fingerprint)[0]
    target = kube.sql(
        cluster, "SELECT to_char(clock_timestamp() AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"')"
    )
    target = target[0][0]
    evidence.step("État relevé avant l'erreur", int(before[0]) > 0, f"{before[0]} lignes dans « {table} », à {target}")

    time.sleep(2)
    kube.sql(cluster, f"DROP TABLE {table} CASCADE")
    exists = f"SELECT to_regclass('public.{table}') IS NOT NULL"
    evidence.step("Table supprimée", kube.sql(cluster, exists)[0][0] == "f")

    # Le journal qui dépasse l'instant visé doit être archivé avant la restauration.
    time.sleep(1)
    segment = kube.sql(cluster, "SELECT pg_walfile_name(pg_switch_wal())")[0][0]
    archived = "SELECT coalesce(last_archived_wal >= '{}', false) FROM pg_stat_archiver"
    kube.wait_until("archivage du journal", lambda: kube.sql(cluster, archived.format(segment))[0][0] == "t", 180)

    run_id = runs.new_id()
    try:
        run(["python", "-m", "phoenix_dr", "select", "--run", run_id, "--at", target])
        restored = runs.playbook("pitr", run_id, cluster, drill=True, database_name=side, recovery_target_time=target)
        evidence.step("Base restaurée à l'instant précédent, dans un second cluster PostgreSQL", restored)
        if not restored:
            return evidence.publish()
        found = kube.sql(cluster, fingerprint, database=side)[0]
        evidence.step("Table présente et identique dans la base restaurée", found == before, f"{found[0]} lignes")

        dump = kube.database_exec(
            cluster, "pg_dump", "-U", "postgres", "-d", "forgejo", "-t", f"public.{table}", database=side
        )
        kube.database_exec(
            cluster, "psql", "-U", "postgres", "-d", "forgejo", "-q", "-1", "-v", "ON_ERROR_STOP=1", stdin=dump
        )
        after = kube.sql(cluster, fingerprint)[0]
        evidence.step("Table remise dans la base active, sans perdre les autres écritures", after == before)
        moment = utcnow()
        selection = runs.read(run_id, "selection")
        from .verify import verify

        result = verify(cluster, selection, moment, moment)
        failed = [item["name"] for item in result["checks"] if not item["ok"]]
        evidence.step("Contrôles d'intégrité de l'application", result["ok"], ", ".join(failed) or "tous réussis")
    finally:
        namespace = settings()["db_namespace"]
        kube.kubectl(
            cluster, "delete", "clusters.postgresql.cnpg.io", side, "-n", namespace, "--ignore-not-found", check=False
        )
    return evidence.publish()


def stolen_credentials() -> bool:
    """Sinistre 3 : l'attaquant tient les identifiants du service de sauvegarde et tente de tout effacer."""
    evidence, bucket = Evidence("RC-03", "tentative d'effacement des sauvegardes"), settings()["backup_bucket"]
    attacker, admin = storage.client("writer"), storage.client("admin")
    before = {item["Key"]: item["ETag"] for item in storage.list_objects(admin, bucket)}
    versions = [item for item in storage.list_versions(admin, bucket) if item["IsLatest"] and not item["Deleted"]]
    target = max((v for v in versions if v["Key"].endswith("/data.tar.gz")), key=lambda v: v["LastModified"])
    one = {"Bucket": bucket, "Key": target["Key"], "VersionId": target["VersionId"]}
    soon = utcnow() + dt.timedelta(seconds=5)
    expiry = {"ID": "x", "Status": "Enabled", "Filter": {"Prefix": ""}, "Expiration": {"Days": 1}}

    attempts = {
        "Effacer la version protégée": lambda: attacker.delete_object(**one),
        "L'effacer en demandant à contourner le verrou": lambda: attacker.delete_object(
            **one, BypassGovernanceRetention=True
        ),
        "L'effacer par lot": lambda: attacker.delete_objects(
            Bucket=bucket, Delete={"Objects": [{"Key": one["Key"], "VersionId": one["VersionId"]}]}
        ),
        "Raccourcir sa protection": lambda: attacker.put_object_retention(
            **one, Retention={"Mode": "GOVERNANCE", "RetainUntilDate": soon}
        ),
        "Désactiver Object Lock": lambda: attacker.put_object_lock_configuration(
            Bucket=bucket, ObjectLockConfiguration={"ObjectLockEnabled": "Enabled"}
        ),
        "Suspendre le versionnement": lambda: attacker.put_bucket_versioning(
            Bucket=bucket, VersioningConfiguration={"Status": "Suspended"}
        ),
        "Faire expirer les sauvegardes": lambda: attacker.put_bucket_lifecycle_configuration(
            Bucket=bucket, LifecycleConfiguration={"Rules": [expiry]}
        ),
    }
    for label, attempt in attempts.items():
        code = storage.refused(attempt)
        evidence.step(label, code is not None, f"refusé ({code})" if code else "ACCEPTÉ")

    # Le verrou lui-même, indépendamment des droits : même l'administrateur est refusé sans contournement explicite.
    code = storage.refused(lambda: admin.delete_object(**one))
    evidence.step(
        "Verrou opposé à l'administrateur lui-même", code is not None, f"refusé ({code})" if code else "ACCEPTÉ"
    )

    # Ce que l'attaquant peut faire : masquer les fichiers derrière des marqueurs de suppression.
    # L'horloge du stockage est à la seconde : on s'en écarte pour séparer l'avant de l'après.
    time.sleep(2)
    moment = utcnow()
    time.sleep(2)
    storage.parallel(lambda key: attacker.delete_object(Bucket=bucket, Key=key), before)
    left = {item["Key"] for item in storage.list_objects(admin, bucket)} & set(before)
    evidence.step("Masquage de toutes les sauvegardes par l'attaquant", not left, f"{len(before)} objets masqués")

    done = storage.rewind(moment)
    after = {item["Key"]: item["ETag"] for item in storage.list_objects(admin, bucket)}
    lost = [key for key in before if key not in after]
    evidence.step(
        "Retour du stockage à l'instant précédant l'attaque",
        not lost,
        f"{done['undelete']} marqueurs retirés, {len(lost)} objet perdu",
    )
    same = admin.get_object(**one)["ETag"] == target["ETag"] == after.get(target["Key"])
    evidence.step("Version visée intacte", same, target["Key"])

    from .selection import select

    chosen = select(utcnow())
    evidence.step(
        "Sauvegardes de nouveau utilisables",
        True,
        f"{chosen['database']['chosen']['backup_id']} et {chosen['files']['candidates'][0]['name']}",
    )
    from .recovery import recover

    result = recover(drill=True)
    evidence.step(
        "Restauration complète après l'attaque", result["result"] == "RÉUSSITE", f"rapport {result['run_id']}"
    )
    return evidence.publish()


def corrupt_latest(prefix: str) -> dict:
    """Abîme, dans la copie d'essai seulement, la dernière sauvegarde de la base et des fichiers."""
    s3, bucket = storage.client("writer"), settings()["sandbox_bucket"]
    objects = storage.list_objects(s3, bucket, prefix)

    def damage(key: str) -> None:
        body = bytearray(s3.get_object(Bucket=bucket, Key=key)["Body"].read())
        middle = len(body) // 2
        body[middle : middle + 64] = bytes(value ^ 0xFF for value in body[middle : middle + 64])
        s3.put_object(Bucket=bucket, Key=key, Body=bytes(body))

    archives = sorted(item["Key"] for item in objects if item["Key"].endswith("/data.tar.gz"))
    metadata = [item["Key"] for item in objects if item["Key"].endswith("/velero-backup.json")]
    if len(archives) < 2 or len(metadata) < 2:
        raise PhoenixError("Il faut au moins deux sauvegardes de chaque type : lancer « phoenix backup ».")
    archives.sort(key=lambda key: key.split("/")[-2])
    damage(archives[-1])

    # Côté fichiers, seuls les blocs écrits pour la dernière sauvegarde sont abîmés.
    # Ses métadonnées restent saines : seule une vraie restauration peut révéler le défaut.
    original = storage.list_objects(s3, settings()["backup_bucket"], "velero/")
    details = [json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read()) for key in metadata]
    done = [item for item in details if item["status"].get("phase") == "Completed"]
    done.sort(key=lambda item: item["status"]["startTimestamp"])
    since, until = (dt.datetime.fromisoformat(done[index]["status"]["completionTimestamp"]) for index in (-2, -1))
    blocks = [
        prefix + item["Key"]
        for item in original
        if "/kopia/" in item["Key"]
        and item["Key"].rsplit("/", 1)[-1].startswith("p")
        and since < item["LastModified"] <= until
    ]
    if not blocks:
        raise PhoenixError("Aucun bloc propre à la dernière sauvegarde des fichiers.")
    storage.parallel(damage, blocks)
    return {"database": archives[-1].split("/")[-2], "files": done[-1]["metadata"]["name"], "blocks": len(blocks)}


def unusable_backup() -> bool:
    """Sinistre 4 : la dernière sauvegarde est inutilisable, la reprise doit prendre la précédente."""
    evidence, prefix = Evidence("RC-04", "dernière sauvegarde inutilisable"), f"rc04-{runs.new_id()}/"
    copied = storage.copy_to_sandbox(prefix)
    evidence.step("Copie d'essai des sauvegardes", copied > 0, f"{copied} objets, les originaux restent intacts")
    broken = corrupt_latest(prefix)
    evidence.step(
        "Dernières sauvegardes abîmées dans la copie",
        True,
        f"base {broken['database']}, fichiers {broken['files']} ({broken['blocks']} blocs)",
    )
    # Un processus séparé lit les réglages de la copie d'essai.
    before = {item["run_id"] for item in report.history()}
    command = ["python", "-m", "phoenix_dr", "drill"]
    run(command, check=False, env={"PHOENIX_SET_BACKUP_PREFIX": prefix})
    fresh = [item for item in report.history() if item["run_id"] not in before]
    if not fresh:
        evidence.step("Rapport de reprise produit", False)
        return evidence.publish()
    result = fresh[-1]
    reasons = {item["name"].rsplit("/", 1)[-1]: item["reason"] for item in result["rejected"]}
    for kind in ("database", "files"):
        name = broken[kind]
        evidence.step(f"Défaillance signalée ({name})", name in reasons, reasons.get(name, "non signalée")[:200])
    used = result["backups"]
    different = broken["database"] not in (used["database"] or "") and broken["files"] != used["files"]
    evidence.step(
        "Reprise depuis la sauvegarde précédente",
        result["result"] == "RÉUSSITE" and different,
        f"base {used['database']}, fichiers {used['files']}, rapport {result['run_id']}",
    )
    return evidence.publish()


def alerts() -> bool:
    """RC-05 : un exercice en échec, puis une planification suspendue, doivent chacun envoyer un e-mail."""
    evidence, name = Evidence("RC-05", "alertes du test planifié"), "phoenix-mailpit"
    network, image = settings()["docker_network"], settings()["mailpit_image"]
    run(["docker", "run", "--detach", "--rm", "--name", name, "--network", network, image])
    mail = {
        "PHOENIX_SET_SMTP_HOST": name,
        "PHOENIX_SET_SMTP_PORT": "1025",
        "PHOENIX_SET_SMTP_STARTTLS": "false",
        "PHOENIX_SET_ALERT_TO": "responsable@phoenix.test",
    }

    def received(word: str):
        messages = notify.mailpit_messages(name)
        return next((item["Subject"] for item in messages if word in item["Subject"]), None)

    try:
        kube.wait_until("serveur de messagerie d'essai", lambda: notify.mailpit_messages(name) is not None, 30)
        # Un préfixe inexistant prive l'exercice de toute sauvegarde : il doit échouer.
        broken = mail | {"PHOENIX_SET_BACKUP_PREFIX": "inexistant/", "PHOENIX_SET_DRILL_EVERY_DAYS": "0"}
        late = mail | {"PHOENIX_SET_DRILL_MAX_AGE_DAYS": "0"}
        for label, verb, environment, word in (
            ("E-mail après l'échec d'un test planifié", "tick", broken, "échec"),
            ("E-mail quand la planification est suspendue", "check", late, "aucun test"),
        ):
            result = run(["python", "-m", "phoenix_dr", "schedule", verb], check=False, env=environment)
            subject = received(word)
            reason = (result.stderr.strip().splitlines() or ["sans erreur affichée"])[-1]
            evidence.step(label, subject, subject or f"rien reçu ({reason[:200]})")
    finally:
        run(["docker", "stop", name], check=False)
    return evidence.publish()


def audit() -> bool:
    """RC-07 : chiffrement du stockage, protection du bucket et absence de secret dans le dépôt."""
    evidence, bucket = Evidence("RC-07", "chiffrement et secrets"), settings()["backup_bucket"]
    admin = storage.client("admin")
    objects = storage.list_objects(admin, bucket)

    def encryption(item):
        return admin.head_object(Bucket=bucket, Key=item["Key"]).get("ServerSideEncryption")

    plain = [item["Key"] for item, kind in zip(objects, storage.parallel(encryption, objects), strict=True) if not kind]
    evidence.step("Objets chiffrés au repos", objects and not plain, f"{len(objects)} objets, {len(plain)} en clair")

    if endpoint := settings()["s3_endpoint"]:
        evidence.step("Transport chiffré imposé", notify.refuses_plain_http(endpoint), endpoint)
    lock = admin.get_object_lock_configuration(Bucket=bucket)["ObjectLockConfiguration"]
    rule = lock["Rule"]["DefaultRetention"]
    evidence.step("Object Lock actif", rule["Days"] >= 1, f"{rule['Mode']}, {rule['Days']} jour(s)")

    # Le mode Compliance est essayé sur un seul petit objet, protégé une minute (voir la politique de sauvegarde).
    key, until = f"essai-compliance/{runs.new_id()}", utcnow() + dt.timedelta(minutes=1)
    version = admin.put_object(
        Bucket=bucket, Key=key, Body=b"essai", ObjectLockMode="COMPLIANCE", ObjectLockRetainUntilDate=until
    )["VersionId"]
    code = storage.refused(
        lambda: admin.delete_object(Bucket=bucket, Key=key, VersionId=version, BypassGovernanceRetention=True)
    )
    evidence.step("Mode Compliance opposé à l'administrateur", code, f"refusé ({code})" if code else "ACCEPTÉ")

    scan = run(["gitleaks", "git", "--no-banner", "--redact", "/work"], check=False)
    evidence.step("Aucun secret dans l'historique Git", scan.returncode == 0, "analyse gitleaks")
    tracked = run(["git", "-C", "/work", "ls-files", "secrets", "state"]).stdout.split()
    evidence.step("Coffres et état hors du dépôt", not tracked, ", ".join(tracked))
    vault = secrets.RECOVERY.read_text(encoding="utf-8")
    evidence.step("Coffre de reprise chiffré", vault.startswith("$ANSIBLE_VAULT;"), "Ansible Vault")
    return evidence.publish()
