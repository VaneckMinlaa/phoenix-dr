"""Contrôles d'intégrité et calcul du RPO."""

import datetime as dt
import hashlib

from phoenix_dr import verify
from phoenix_dr.config import PhoenixError


def line(number, moment, digest=None):
    content = f"{number} {moment}"
    return f"{number:09d}.txt\t{content}\t{digest or hashlib.sha256(content.encode()).hexdigest()}"


def test_intact_witness_files():
    listing = "\n".join([line(1, "2026-12-29T10:00:00Z"), line(2, "2026-12-29T10:01:00Z")])
    records, problems = verify.check_witness_files(listing)
    assert [number for number, _ in records] == [1, 2]
    assert problems == []


def test_corrupted_missing_and_truncated_witness_files_are_reported():
    listing = "\n".join(
        [line(1, "2026-12-29T10:00:00Z"), line(3, "2026-12-29T10:02:00Z"), line(4, "x", "0" * 64), "000000005.txt\t\t"]
    )
    _, problems = verify.check_witness_files(listing)
    assert len(problems) == 3
    assert "discontinue" in problems[-1]


def test_rpo_ignores_what_was_written_after_the_recovery():
    outage = dt.datetime(2026, 12, 29, 10, 0, tzinfo=dt.UTC)
    before, after = outage - dt.timedelta(seconds=40), outage + dt.timedelta(minutes=5)
    assert verify.last_before([before, after], outage) == before
    assert verify.last_before([after], outage) is None


def test_repository_differences_are_listed():
    expected = {"head": "a", "files": {"x": "1", "y": "2"}, "attachments": {"v1/z": "3"}, "issues": 4}
    assert verify.compare(expected, expected) == []
    actual = {"head": "b", "files": {"x": "1"}, "attachments": {"v1/z": "9"}, "issues": 3}
    assert len(verify.compare(expected, actual)) == 4


def test_an_error_during_a_check_is_a_failed_check():
    checks = verify.Checks()

    def broken():
        raise PhoenixError("base injoignable")

    checks.attempt("Base", broken)
    assert checks.results == [{"name": "Base", "ok": False, "detail": "base injoignable"}]


def test_damaged_repository_is_not_confused_with_one_created_too_late():
    saved = {"alice/site.git", "alice/majuscule.git"}
    damaged, orphans = verify.classify(["alice/site", "alice/Majuscule", "bachir/nouveau"], saved)
    assert damaged == ["alice/site", "alice/Majuscule"]
    assert orphans == ["bachir/nouveau"]
