"""Rapport : verdicts, mesures et cas d'échec."""

import pytest

from phoenix_dr import report, runs

META = {
    "cluster": "phoenix-secours",
    "drill": False,
    "outage_at": "2026-12-29T10:00:00Z",
    "outage_source": "relevé par la simulation",
    "started_at": "2026-12-29T10:00:05Z",
}
SELECTION = {
    "bucket": "b",
    "prefix": "",
    "database": {"chosen": {"server": "s", "backup_id": "i"}, "rejected": [{"name": "s/j", "reason": "illisible"}]},
    "files": {"candidates": [], "rejected": []},
}
VERIFY = {
    "ok": True,
    "checks": [{"name": "Comptes", "ok": True, "detail": "4"}],
    "warnings": [],
    "restored_at": "2026-12-29T10:06:00Z",
    "rpo_database": 30,
    "rpo_files": 600,
    "gap": 570,
    "files_backup": "f",
}


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    monkeypatch.setattr(runs, "STATE", tmp_path)
    monkeypatch.setattr(report, "REPORTS", tmp_path / "reports")

    def write(**parts):
        for name, value in parts.items():
            runs.write("essai", name, value)

    return write


def test_success_report_contains_every_required_field(prepared):
    prepared(meta=META, selection=SELECTION, verify=VERIFY)
    result = report.publish("essai", True)
    assert result["result"] == "RÉUSSITE"
    assert result["measures"]["rto"] == 360
    assert result["targets_met"] is True
    text = report.markdown(result)
    for expected in ("6 min 0 s", "30 s", "10 min 0 s", "s/i", "Sauvegardes écartées", "illisible", "Comptes"):
        assert expected in text


def test_missed_target_is_shown_without_hiding_the_success(prepared):
    prepared(meta=META, selection=SELECTION, verify=VERIFY | {"rpo_files": 4000})
    result = report.publish("essai", True)
    assert (result["result"], result["targets_met"]) == ("RÉUSSITE", False)
    assert "**manquée**" in report.markdown(result)


def test_failure_before_selection_still_gives_a_report(prepared):
    prepared(meta=META | {"error": "voir le journal"})
    result = report.publish("essai", False)
    assert result["result"] == "ÉCHEC"
    assert result["measures"]["rto"] is None
    assert "voir le journal" in report.markdown(result)


def test_failed_checks_never_count_as_a_recovery(prepared):
    prepared(meta=META, selection=SELECTION, verify=VERIFY | {"ok": False})
    result = report.publish("essai", True)
    assert (result["result"], result["restored_at"]) == ("ÉCHEC", None)


@pytest.mark.parametrize(
    ("seconds", "text"), [(None, "non mesuré"), (5, "5 s"), (60, "1 min 0 s"), (3725, "1 h 2 min 5 s")]
)
def test_duration(seconds, text):
    assert report.duration(seconds) == text
