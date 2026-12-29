"""Coffres, réglages et surveillance du test planifié."""

import datetime as dt

import pytest
from cryptography import x509

from phoenix_dr import config, notify, report, secrets, watch
from phoenix_dr.config import PhoenixError, iso, utcnow


@pytest.fixture
def vaults(tmp_path, monkeypatch):
    monkeypatch.setenv("PHOENIX_VAULT_PASSWORD", "essai")
    monkeypatch.setattr(secrets, "RECOVERY", tmp_path / "recovery.yml")
    monkeypatch.setattr(secrets, "STORAGE_ADMIN", tmp_path / "storage-admin.yml")
    return tmp_path


def test_vaults_are_encrypted_separated_and_never_overwritten(vaults):
    secrets.initialise("s3.phoenix.test")
    raw = secrets.RECOVERY.read_text()
    assert raw.startswith("$ANSIBLE_VAULT;")
    recovery = secrets.recovery()
    assert not any("admin_secret" in key or "encryption" in key for key in recovery)
    assert recovery["s3_writer_secret_key"] != recovery["s3_reader_secret_key"]
    assert recovery["velero_repository_password"] != "static-passw0rd"
    secrets.initialise("s3.phoenix.test")
    assert secrets.RECOVERY.read_text() == raw


def test_wrong_password_and_missing_half_are_refused(vaults, monkeypatch):
    secrets.initialise("s3.phoenix.test")
    monkeypatch.setenv("PHOENIX_VAULT_PASSWORD", "autre")
    with pytest.raises(Exception, match="(?i)decrypt"):
        secrets.recovery()
    secrets.STORAGE_ADMIN.rename(vaults / "ailleurs.yml")
    with pytest.raises(PhoenixError, match="Un seul des deux coffres"):
        secrets.initialise("s3.phoenix.test")


def test_server_certificate_matches_host_and_authority():
    certs = secrets.certificates("s3.phoenix.test")
    authority = x509.load_pem_x509_certificate(certs["s3_ca_cert"].encode())
    server = x509.load_pem_x509_certificate(certs["s3_server_cert"].encode())
    server.verify_directly_issued_by(authority)
    names = server.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert "s3.phoenix.test" in names.get_values_for_type(x509.DNSName)


def test_settings_can_be_overridden_for_one_run(monkeypatch):
    config.settings.cache_clear()
    monkeypatch.setenv("PHOENIX_SET_BACKUP_PREFIX", "copie/")
    monkeypatch.setenv("PHOENIX_SET_SMTP_STARTTLS", "false")
    values = config.settings()
    config.settings.cache_clear()
    assert (values["backup_prefix"], values["smtp_starttls"]) == ("copie/", False)


def test_dates_without_timezone_are_refused():
    with pytest.raises(PhoenixError, match="sans fuseau"):
        config.parse_time("2027-03-01T10:00:00")


@pytest.mark.parametrize(("days", "alerted"), [(None, True), (3, False), (9, True)])
def test_missing_drill_is_reported(monkeypatch, days, alerted):
    history = [] if days is None else [{"date": iso(utcnow() - dt.timedelta(days=days))}]
    monkeypatch.setattr(report, "history", lambda: history)
    sent = []
    monkeypatch.setattr(notify, "send", lambda subject, body: sent.append(subject))
    assert watch.check() is not alerted
    assert bool(sent) is alerted


def test_failed_drill_is_reported(monkeypatch):
    from phoenix_dr import recovery

    monkeypatch.setattr(report, "history", list)

    def broken(**_options):
        raise PhoenixError("stockage injoignable")

    monkeypatch.setattr(recovery, "recover", broken)
    sent = []
    monkeypatch.setattr(notify, "send", lambda subject, body: sent.append((subject, body)))
    assert watch.tick() is False
    assert "échec" in sent[0][0]
    assert "stockage injoignable" in sent[0][1]
