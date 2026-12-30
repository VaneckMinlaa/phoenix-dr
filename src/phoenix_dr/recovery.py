"""Reprise, exercice et campagne de cinq reprises."""

import json
import random
import time

from . import forgejo, kube, report, runs
from .config import OUTAGE_FILE, PhoenixError, iso, settings, utcnow


def recover(*, drill: bool = False, outage_at: str | None = None, keep: bool = False) -> dict:
    """Reconstruit l'application sur un cluster neuf et publie le rapport.

    Un exercice travaille à côté du cluster actif, sans rien écrire dans les sauvegardes,
    puis supprime son cluster.
    """
    values, existing = settings(), kube.clusters()
    if drill:
        cluster = values["drill_cluster"]
        if cluster in existing:
            raise PhoenixError(
                f"Un exercice est en cours ou a été interrompu : « phoenix destroy --cluster {cluster} »."
            )
        moment, source = utcnow(), "début de l'exercice"
    else:
        still_there = [name for name in existing if name != values["drill_cluster"]]
        if still_there:
            raise PhoenixError(
                f"Le cluster {still_there[0]} existe encore. Deux clusters actifs écriraient des données divergentes : "
                "le détruire d'abord, ou lancer « phoenix drill » pour un simple exercice."
            )
        last = json.loads(OUTAGE_FILE.read_text(encoding="utf-8"))["cluster"] if OUTAGE_FILE.exists() else None
        cluster = values["primary_cluster"] if last == values["recovery_cluster"] else values["recovery_cluster"]
        moment, source = runs.outage(outage_at)

    run_id = runs.new_id()
    meta = {
        "cluster": cluster,
        "drill": drill,
        "outage_at": iso(moment),
        "outage_source": source,
        "started_at": iso(utcnow()),
    }
    runs.write(run_id, "meta", meta)
    runs.mark(run_id, "début de la reprise")
    finished = False
    try:
        finished = runs.playbook("recover", run_id, cluster, drill=drill)
        if not finished:
            runs.write(run_id, "meta", meta | {"error": f"Voir state/runs/{run_id}/recover.log"})
    finally:
        # Le rapport est produit même après un échec : c'est là qu'il est le plus utile.
        result = report.publish(run_id, finished)
        if drill and not keep and cluster in kube.clusters():
            kube.delete_cluster(cluster)
    if finished and not drill:
        OUTAGE_FILE.unlink(missing_ok=True)
    print(f"\n{report.markdown(result)}\nRapport : reports/{run_id}.md")
    return result


def disaster(cluster: str | None) -> dict:
    event = kube.simulate_outage(cluster or kube.active_cluster())
    OUTAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUTAGE_FILE.write_text(json.dumps(event), encoding="utf-8")
    print(f"Panne simulée : {event['cluster']} détruit à {event['at']}.")
    return event


def campaign(count: int, max_wait: int) -> list[dict]:
    """Enchaîne des pertes totales : chaque cluster restauré devient le suivant à détruire (RC-06)."""
    results = []
    for number in range(1, count + 1):
        pause = random.randint(70, max(70, max_wait))  # noqa: S311 : simple moment de panne aléatoire
        print(f"\n=== Perte totale {number} sur {count}, dans {pause} s ===", flush=True)
        # Un dépôt créé après la dernière sauvegarde des fichiers rend visible l'écart avec la base.
        # L'attente dépasse une minute : le journal qui contient sa création est alors archivé.
        forgejo.add_activity(kube.active_cluster())
        time.sleep(pause)
        disaster(None)
        results.append(recover())
        if results[-1]["result"] != "RÉUSSITE":
            break
    return results


def campaign_summary(results: list[dict], expected: int) -> str:
    lines = [
        f"# Campagne de {expected} pertes totales",
        "",
        "| Reprise | Cluster | Résultat | RTO | RPO base | RPO fichiers | Contrôles |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in results:
        measures = item["measures"]
        passed = sum(1 for check in item["checks"] if check["ok"])
        lines.append(
            f"| {item['run_id']} | {item['cluster']} | {item['result']} | {report.duration(measures['rto'])} "
            f"| {report.duration(measures['rpo_database'])} | {report.duration(measures['rpo_files'])} "
            f"| {passed}/{len(item['checks'])} |"
        )
    success = [item for item in results if item["result"] == "RÉUSSITE"]
    if success:
        worst = {name: max(item["measures"][name] for item in success) for name in ("rto", "rpo_database", "rpo_files")}
        lines.append(
            f"| **Valeur maximale** | | {len(success)}/{expected} | {report.duration(worst['rto'])} "
            f"| {report.duration(worst['rpo_database'])} | {report.duration(worst['rpo_files'])} | |"
        )
    return "\n".join(lines) + "\n"
