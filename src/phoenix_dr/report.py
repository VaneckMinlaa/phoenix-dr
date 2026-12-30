"""Rapport de reprise, en JSON pour les outils et en Markdown pour les lecteurs (EF-07)."""

import json

from . import runs
from .config import REPORTS, iso, parse_time, settings, utcnow


def duration(seconds: int | None) -> str:
    if seconds is None:
        return "non mesuré"
    minutes, rest = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return " ".join(
        part for part in (f"{hours} h" * bool(hours), f"{minutes} min" * bool(minutes or hours), f"{rest} s") if part
    )


def build(run_id: str, finished: bool) -> dict:
    meta = runs.read(run_id, "meta")
    selection = runs.read(run_id, "selection", {})
    checked = runs.read(run_id, "verify", {})
    success = finished and checked.get("ok", False)
    outage = parse_time(meta["outage_at"])
    restored = parse_time(checked["restored_at"]) if checked.get("ok") else None

    rejected = [{"kind": "base", **item} for item in selection.get("database", {}).get("rejected", [])]
    rejected += [{"kind": "fichiers", **item} for item in selection.get("files", {}).get("rejected", [])]
    rejected += [{"kind": "fichiers", **item} for item in runs.read(run_id, "rejected", [])]

    values, targets = (
        {
            "rto": round((restored - outage).total_seconds()) if restored else None,
            "rpo_database": checked.get("rpo_database"),
            "rpo_files": checked.get("rpo_files"),
        },
        {name: settings()[f"target_{name}"] for name in ("rto", "rpo_database", "rpo_files")},
    )

    database = selection.get("database", {}).get("chosen", {})
    warnings = list(checked.get("warnings", []))
    if database.get("missing_after"):
        warnings.append("Un journal PostgreSQL manque : les écritures suivantes n'ont pas pu être rejouées.")
    if meta["drill"]:
        warnings.append(
            "Exercice : le cluster actif continue d'archiver ses journaux, donc le RPO de la base est optimiste. "
            "Seule une perte totale donne la vraie valeur."
        )
    return {
        "run_id": run_id,
        "mode": "exercice" if meta["drill"] else "reprise réelle",
        "date": iso(utcnow()),
        "cluster": meta["cluster"],
        "result": "RÉUSSITE" if success else "ÉCHEC",
        "error": meta.get("error"),
        "outage_at": meta["outage_at"],
        "outage_source": meta["outage_source"],
        "started_at": meta["started_at"],
        "restored_at": checked.get("restored_at") if restored else None,
        "backups": {
            "source": f"{selection.get('bucket', '?')}/{selection.get('prefix', '')}",
            "database": f"{database['server']}/{database['backup_id']}" if database else None,
            "files": checked.get("files_backup"),
        },
        "rejected": rejected,
        "measures": values | {"gap": checked.get("gap")},
        "targets": targets,
        "targets_met": all(values[name] is not None and values[name] < targets[name] for name in targets),
        "checks": checked.get("checks", []),
        "warnings": warnings,
        "timeline": runs.read(run_id, "timeline", []),
    }


def markdown(report: dict) -> str:
    measures, targets = report["measures"], report["targets"]

    def row(label, name):
        value = measures[name]
        verdict = "non mesuré" if value is None else "atteinte" if value < targets[name] else "**manquée**"
        return f"| {label} | {duration(value)} | {duration(targets[name])} | {verdict} |"

    lines = [
        f"# Rapport de reprise {report['run_id']}",
        "",
        f"**Résultat : {report['result']}** ({report['mode']}, cluster `{report['cluster']}`)",
        "",
        "| Rubrique | Valeur |",
        "| --- | --- |",
        f"| Panne | {report['outage_at']} ({report['outage_source']}) |",
        f"| Début de la reprise | {report['started_at']} |",
        f"| Service rétabli et contrôlé | {report['restored_at'] or 'non'} |",
        f"| Sauvegarde de la base | `{report['backups']['database']}` |",
        f"| Sauvegarde des fichiers | `{report['backups']['files']}` |",
        f"| Stockage | `{report['backups']['source']}` |",
        "",
        "## Mesures",
        "",
        "| Indicateur | Mesuré | Cible | Verdict |",
        "| --- | --- | --- | --- |",
        row("RTO", "rto"),
        row("RPO de la base", "rpo_database"),
        row("RPO des fichiers", "rpo_files"),
        "",
        f"Écart entre le dernier enregistrement et le dernier fichier restaurés : {duration(measures['gap'])}.",
        "",
        "## Contrôles",
        "",
        "| Contrôle | Résultat | Détail |",
        "| --- | --- | --- |",
        *[f"| {c['name']} | {'réussi' if c['ok'] else '**échoué**'} | {c['detail']} |" for c in report["checks"]],
    ]
    if report["rejected"]:
        lines += ["", "## Sauvegardes écartées", "", "La reprise a utilisé une sauvegarde plus ancienne.", ""]
        lines += [f"- {item['kind']} `{item['name']}` : {item['reason']}" for item in report["rejected"]]
    if report["warnings"]:
        lines += ["", "## Points d'attention", "", *[f"- {item}" for item in report["warnings"]]]
    if report["error"]:
        lines += ["", "## Erreur", "", report["error"]]
    if report["timeline"]:
        outage = parse_time(report["outage_at"])
        lines += ["", "## Déroulement", "", "| Temps écoulé depuis la panne | Étape |", "| --- | --- |"]
        for item in report["timeline"]:
            lines.append(f"| {duration((parse_time(item['at']) - outage).total_seconds())} | {item['step']} |")
    return "\n".join(lines) + "\n"


def publish(run_id: str, finished: bool) -> dict:
    report = build(run_id, finished)
    REPORTS.mkdir(exist_ok=True)
    text = json.dumps(report, indent=2, ensure_ascii=False)
    (REPORTS / f"{run_id}.json").write_text(text + "\n", encoding="utf-8")
    (REPORTS / f"{run_id}.md").write_text(markdown(report), encoding="utf-8")
    return report


def history() -> list[dict]:
    """Rapports de reprise, du plus ancien au plus récent."""
    found = [json.loads(path.read_text(encoding="utf-8")) for path in REPORTS.glob("20*.json")]
    return sorted(found, key=lambda item: item["date"])
