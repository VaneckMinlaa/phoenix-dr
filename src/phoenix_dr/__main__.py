"""Ligne de commande de phoenix-dr."""

import argparse
import json
import subprocess
import sys

from . import kube, recovery, restore, runs, scenarios, secrets, selection, storage, verify, watch
from .config import REPORTS, PhoenixError, parse_time, settings, utcnow


def confirm(question: str, assumed: bool) -> None:
    if assumed:
        return
    if not sys.stdin.isatty():
        raise PhoenixError(f"{question} Ajouter --yes pour confirmer.")
    if input(f"{question} Écrire « oui » pour continuer : ").strip().lower() != "oui":
        raise PhoenixError("Annulé, rien n'a été modifié.")


def init(_args) -> bool:
    endpoint = settings()["s3_endpoint"]
    host = endpoint.split("//")[-1].split(":")[0] if endpoint else "localhost"
    print("\n".join(secrets.initialise(host)))
    return True


def playbook(name: str, cluster: str) -> bool:
    return runs.playbook(name, runs.new_id(), cluster)


def install(_args) -> bool:
    if existing := kube.clusters():
        raise PhoenixError(f"Déjà installé : {', '.join(existing)}.")
    return playbook("install", settings()["primary_cluster"])


def backup(args) -> bool:
    cluster = args.cluster or kube.active_cluster()
    done = kube.back_up_now(cluster)
    # Une sauvegarde n'est annoncée réussie qu'après avoir été relue.
    chosen = kube.wait_until("relecture de la sauvegarde", lambda: readable(done["files"]), 120)
    print(f"Sauvegardes relues : base {chosen['database']['chosen']['backup_id']}, fichiers {done['files']}.")
    return True


def readable(files: str) -> dict | None:
    chosen = selection.select(utcnow())
    return chosen if chosen["files"]["candidates"][0]["name"] == files else None


def status(_args) -> bool:
    lines = watch.status()
    for label, ok, detail in lines:
        print(f"[{'ok' if ok else 'ALERTE'}] {label} : {detail}")
    print(f"Clusters : {', '.join(kube.clusters()) or 'aucun'}")
    return all(ok for _, ok, _ in lines)


def disaster(args) -> bool:
    cluster = args.cluster or kube.active_cluster()
    confirm(f"Le cluster {cluster} et ses données vont être détruits.", args.yes)
    recovery.disaster(cluster)
    return True


def recover(args) -> bool:
    return recovery.recover(outage_at=args.outage_at)["result"] == "RÉUSSITE"


def drill(args) -> bool:
    return recovery.recover(drill=True, keep=args.keep)["result"] == "RÉUSSITE"


def campaign(args) -> bool:
    confirm(f"Le cluster actif va être détruit et reconstruit {args.runs} fois.", args.yes)
    results = recovery.campaign(args.runs, args.max_wait)
    summary = recovery.campaign_summary(results, args.runs)
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / f"rc-06-{runs.new_id()}.md").write_text(summary, encoding="utf-8")
    print(summary)
    return len(results) == args.runs and all(r["result"] == "RÉUSSITE" and r["targets_met"] for r in results)


def scenario(args) -> bool:
    if args.name == "perte-totale":
        cluster = kube.active_cluster()
        confirm(f"Le cluster {cluster} et ses données vont être détruits.", args.yes)
        recovery.disaster(cluster)
        return recovery.recover()["result"] == "RÉUSSITE"
    actions = {
        "table-supprimee": scenarios.lost_table,
        "effacement": scenarios.stolen_credentials,
        "sauvegarde-inutilisable": scenarios.unusable_backup,
        "alertes": scenarios.alerts,
    }
    return actions[args.name]()


def rewind(args) -> bool:
    moment = parse_time(args.at)
    confirm(f"Les suppressions faites dans le stockage depuis {args.at} vont être annulées.", args.yes)
    done = storage.rewind(moment)
    print(f"{done['undelete']} marqueurs retirés, {done['restore']} versions rétablies.")
    return True


def schedule(args) -> bool:
    if args.verb == "start":
        watch.start_services()
    elif args.verb == "stop":
        watch.stop_services()
    elif args.verb == "run":
        watch.loop(watch.tick, 600)
    elif args.verb == "watch":
        watch.loop(watch.check, 86400)
    elif args.verb == "tick":
        return watch.tick()
    elif args.verb == "check":
        return watch.check()
    print(watch.services())
    return True


def destroy(args) -> bool:
    targets = [args.cluster] if args.cluster else kube.clusters()
    confirm(f"Vont être détruits : {', '.join(targets) or 'aucun cluster'}. Les sauvegardes sont conservées.", args.yes)
    for cluster in targets:
        kube.delete_cluster(cluster)
        print(f"{cluster} détruit.")
    return True


def shell(args) -> bool:
    return subprocess.run(args.command or ["bash"], check=False).returncode == 0


# Étapes internes, appelées par les playbooks.


def select(args) -> bool:
    meta = runs.read(args.run, "meta", {})
    limit = parse_time(args.at or meta["outage_at"])
    runs.write(args.run, "selection", selection.select(limit))
    runs.mark(args.run, "sauvegardes choisies")
    return True


def reject(args) -> bool:
    entry = {"name": args.backup, "reason": args.reason.strip()}
    runs.write(args.run, "rejected", [*runs.read(args.run, "rejected", []), entry])
    return True


def seed(args) -> bool:
    from .forgejo import seed as create

    reference = create(args.cluster)
    print(f"{reference['users']} comptes et {len(reference['repositories'])} dépôts de test créés.")
    return True


def storage_access(_args) -> bool:
    storage.configure_local_access(json.load(sys.stdin))
    return True


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="phoenix", description="Reprise après sinistre Kubernetes, testée et mesurée.")
    commands = root.add_subparsers(title="commandes", metavar="commande", required=True)

    def add(name: str, action, text: str | None, *options):
        command = commands.add_parser(name, help=text) if text else commands.add_parser(name)
        for flags, settings_ in options:
            command.add_argument(*flags, **settings_)
        command.set_defaults(action=action)

    yes = (["--yes"], {"action": "store_true", "help": "ne pas demander de confirmation"})
    cluster = (["--cluster"], {"help": "cluster visé (par défaut, le cluster actif)"})
    add("init", init, "créer les coffres de secrets")
    add("storage", lambda _: playbook("storage", settings()["primary_cluster"]), "créer le stockage local protégé")
    add("install", install, "installer le cluster principal, l'application et les sauvegardes")
    add("backup", backup, "sauvegarder maintenant, puis relire la sauvegarde", cluster)
    add("status", status, "contrôle quotidien des sauvegardes")
    add("disaster", disaster, "simuler la perte totale du cluster actif", cluster, yes)
    add("recover", recover, "reprendre sur un cluster neuf, contrôler et produire le rapport",
        (["--outage-at"], {"help": "instant de la panne, exemple 2027-03-01T10:00:00Z"}))  # fmt: skip
    add("drill", drill, "exercice de reprise à côté du cluster actif",
        (["--keep"], {"action": "store_true", "help": "conserver le cluster d'exercice"}))  # fmt: skip
    names = ["table-supprimee", "perte-totale", "effacement", "sauvegarde-inutilisable", "alertes"]
    add("scenario", scenario, "jouer un sinistre et en garder la preuve", (["name"], {"choices": names}), yes)
    add("campaign", campaign, "enchaîner plusieurs pertes totales",
        (["--runs"], {"type": int, "default": 5}),
        (["--max-wait"], {"type": int, "default": 90, "help": "attente maximale avant chaque panne, en secondes"}),
        yes)  # fmt: skip
    add("audit", lambda _: scenarios.audit(), "contrôler le chiffrement et l'absence de secrets")
    add("rewind", rewind, "annuler des suppressions dans le stockage", (["--at"], {"required": True}), yes)
    actions = ["start", "stop", "status", "run", "watch", "tick", "check"]
    add(
        "schedule",
        schedule,
        "test hebdomadaire et alertes",
        (["verb"], {"choices": actions, "metavar": "start|stop|status"}),
    )
    add("destroy", destroy, "supprimer les clusters, en gardant les sauvegardes", cluster, yes)
    add("shell", shell, "ouvrir la boîte à outils", (["command"], {"nargs": argparse.REMAINDER}))

    run_id, chosen = (["--run"], {"required": True}), (["--backup"], {"required": True})
    target = (["--cluster"], {"required": True})
    add("select", select, None, run_id, (["--at"], {}))
    add(
        "restore-files",
        lambda a: restore.restore_files(a.run, a.cluster, a.backup) or True,
        None,
        run_id,
        target,
        chosen,
    )
    add("verify", lambda a: verify.verify_run(a.run, a.cluster, a.backup) or True, None, run_id, target, chosen)
    add("repair", lambda a: verify.repair_run(a.run, a.cluster) or True, None, run_id, target)
    add("reject", reject, None, run_id, chosen, (["--reason"], {"required": True}))
    add("kubeconfig", lambda a: kube.write_kubeconfig(a.cluster) or True, None, target)
    add("seed", seed, None, target)
    add("storage-access", storage_access, None)
    return root


def main() -> int:
    args = parser().parse_args()
    try:
        return 0 if args.action(args) else 1
    except PhoenixError as error:
        print(f"Erreur : {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
