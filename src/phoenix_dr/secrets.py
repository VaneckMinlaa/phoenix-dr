"""Coffres Ansible Vault : un pour la reprise, un pour l'administration du stockage.

Les deux sont séparés pour que la reprise et le service de sauvegarde
ne disposent jamais des droits qui lèvent la protection.
"""

import base64
import datetime as dt
import os
import pathlib
import secrets as random

import yaml
from ansible.parsing.vault import VaultLib, VaultSecret
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from .config import SECRETS, PhoenixError

PASSWORD_FILE = pathlib.Path.home() / ".phoenix-dr" / "vault-pass"
RECOVERY = SECRETS / "recovery.yml"
STORAGE_ADMIN = SECRETS / "storage-admin.yml"


def _vault() -> VaultLib:
    password = os.environ.get("PHOENIX_VAULT_PASSWORD")
    if not password:
        if not PASSWORD_FILE.exists():
            raise PhoenixError(f"Mot de passe du coffre introuvable ({PASSWORD_FILE}). Lancer « phoenix init ».")
        password = PASSWORD_FILE.read_text(encoding="utf-8").strip()
    return VaultLib([("default", VaultSecret(password.encode()))])


def load(path: pathlib.Path) -> dict:
    if not path.exists():
        raise PhoenixError(f"Coffre introuvable : {path.name}. Lancer « phoenix init » ou le recopier.")
    return yaml.safe_load(_vault().decrypt(path.read_bytes()))


def save(path: pathlib.Path, values: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(values, sort_keys=True, allow_unicode=True)
    path.write_bytes(_vault().encrypt(text))


def recovery() -> dict:
    return load(RECOVERY)


def storage_admin() -> dict:
    return load(STORAGE_ADMIN)


def certificates(host: str) -> dict:
    """Crée une autorité privée et le certificat du stockage local."""
    now = dt.datetime.now(dt.UTC)

    def build(subject, issuer, key, signer, extensions):
        builder = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(hours=1))
            .not_valid_after(now + dt.timedelta(days=825))
        )
        for extension, critical in extensions:
            builder = builder.add_extension(extension, critical=critical)
        return builder.sign(signer, hashes.SHA256())

    def name(value):
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, value)])

    ca_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    ca_id = x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key())
    usage = {
        "digital_signature": False, "content_commitment": False, "key_encipherment": False,
        "data_encipherment": False, "key_agreement": False, "key_cert_sign": False,
        "crl_sign": False, "encipher_only": False, "decipher_only": False,
    }  # fmt: skip
    ca = build(name("phoenix-dr CA"), name("phoenix-dr CA"), ca_key, ca_key, [
        (x509.BasicConstraints(ca=True, path_length=0), True),
        (x509.KeyUsage(**{**usage, "key_cert_sign": True, "crl_sign": True}), True),
        (ca_id, False),
    ])  # fmt: skip
    server = build(name(host), ca.subject, key, ca_key, [
        (x509.BasicConstraints(ca=False, path_length=None), True),
        (x509.KeyUsage(**{**usage, "digital_signature": True}), True),
        (x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False),
        (x509.SubjectAlternativeName([x509.DNSName(host), x509.DNSName("localhost")]), False),
        (x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False),
        (x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(ca_id), False),
    ])  # fmt: skip
    pem = serialization.Encoding.PEM
    private = key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return {
        "s3_ca_cert": ca.public_bytes(pem).decode(),
        "s3_server_cert": server.public_bytes(pem).decode(),
        "s3_server_key": private.decode(),
    }


def initialise(host: str) -> list[str]:
    """Crée le mot de passe et les coffres manquants, sans jamais écraser l'existant."""
    messages = []
    if not PASSWORD_FILE.exists() and not os.environ.get("PHOENIX_VAULT_PASSWORD"):
        if RECOVERY.exists() or STORAGE_ADMIN.exists():
            raise PhoenixError("Un coffre existe mais son mot de passe manque : le remettre en place, ne pas en créer.")
        PASSWORD_FILE.parent.mkdir(parents=True, exist_ok=True)
        PASSWORD_FILE.write_text(random.token_urlsafe(32) + "\n", encoding="utf-8")
        PASSWORD_FILE.chmod(0o600)
        messages.append("Mot de passe du coffre créé : le copier dans un gestionnaire de mots de passe.")
    if RECOVERY.exists() != STORAGE_ADMIN.exists():
        raise PhoenixError("Un seul des deux coffres est présent : les recréer séparément casserait leurs liens.")
    if RECOVERY.exists():
        recovery(), storage_admin()
        return [*messages, "Coffres déjà présents et lisibles : rien n'a été modifié."]

    certs = certificates(host)
    save(RECOVERY, {
        "s3_ca_cert": certs["s3_ca_cert"],
        "s3_writer_access_key": "phoenix-sauvegarde",
        "s3_writer_secret_key": random.token_urlsafe(30),
        "s3_reader_access_key": "phoenix-reprise",
        "s3_reader_secret_key": random.token_urlsafe(30),
        "velero_repository_password": random.token_urlsafe(32),
        "database_password": random.token_urlsafe(24),
        "forgejo_admin_user": "phoenix-admin",
        "forgejo_admin_password": random.token_urlsafe(18),
        "forgejo_secret_key": random.token_urlsafe(48),
        "forgejo_internal_token": random.token_urlsafe(64),
        "forgejo_jwt_secret": base64.urlsafe_b64encode(random.token_bytes(32)).rstrip(b"=").decode(),
        "smtp_user": "",
        "smtp_password": "",
    })  # fmt: skip
    save(STORAGE_ADMIN, {
        "s3_admin_access_key": "phoenix-admin-stockage",
        "s3_admin_secret_key": random.token_urlsafe(30),
        "s3_encryption_key": base64.b64encode(random.token_bytes(32)).decode(),
        "s3_server_cert": certs["s3_server_cert"],
        "s3_server_key": certs["s3_server_key"],
    })  # fmt: skip
    return [*messages, "Coffres créés dans secrets/ : en garder une copie hors de ce poste."]
