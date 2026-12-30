"""Données de test : création dans Forgejo et référence d'intégrité."""

import base64
import hashlib
import json
import pathlib
import random
import shutil
import tempfile

import requests

from . import secrets, storage
from .config import PhoenixError, iso, run, settings, utcnow

USERS = ("alice", "bachir", "chloe")
REPOSITORIES = (
    ("alice", "site-vitrine"),
    ("alice", "outils-cloud"),
    ("bachir", "suivi-budget"),
    ("bachir", "documentation"),
    ("chloe", "analyse-donnees"),
)
ISSUES = 4
ATTACHMENT_BYTES = 2_000_000


class Forgejo:
    def __init__(self, cluster: str):
        vault = secrets.recovery()
        self.url = f"http://k3d-{cluster}-server-0:{settings()['app_node_port']}"
        self.http = requests.Session()
        self.http.auth = (vault["forgejo_admin_user"], vault["forgejo_admin_password"])
        token = base64.b64encode(":".join(self.http.auth).encode()).decode()
        self.git_header = f"http.extraHeader=Authorization: Basic {token}"

    def call(self, method: str, path: str, **options):
        try:
            answer = self.http.request(method, f"{self.url}/api/v1{path}", timeout=30, **options)
        except requests.RequestException as error:
            raise PhoenixError(f"Forgejo injoignable : {error}") from error
        if not answer.ok:
            raise PhoenixError(f"Forgejo a répondu {answer.status_code} à {method} {path} : {answer.text[:200]}")
        return answer.json() if answer.text else None

    def healthy(self) -> bool:
        try:
            answer = self.http.get(f"{self.url}/api/healthz", timeout=5)
        except requests.RequestException:
            return False
        return answer.ok and answer.json().get("status") == "pass"

    def count(self, path: str, **params) -> int:
        """Nombre total d'éléments d'une liste, donné par l'en-tête de pagination."""
        answer = self.http.get(f"{self.url}/api/v1{path}", params={"limit": 1, **params}, timeout=30)
        if not answer.ok:
            raise PhoenixError(f"Forgejo a répondu {answer.status_code} à GET {path}")
        return int(answer.headers["X-Total-Count"])

    def download(self, url: str) -> bytes:
        # L'adresse publique vise localhost : seul le chemin est repris.
        answer = self.http.get(self.url + "/" + url.split("/", 3)[3], timeout=60)
        if not answer.ok:
            raise PhoenixError(f"Téléchargement refusé : {answer.status_code}")
        return answer.content


def _content(seed: str, size: int) -> bytes:
    return random.Random(seed).randbytes(size)  # noqa: S311 : données de test reproductibles


def seed(cluster: str) -> dict:
    """Crée des comptes, dépôts, tickets et pièces jointes, puis enregistre leur référence."""
    api = Forgejo(cluster)
    password = secrets.recovery()["forgejo_admin_password"]
    for user in USERS:
        account = {"username": user, "email": f"{user}@phoenix.test", "password": password}
        api.call("POST", "/admin/users", json=account | {"must_change_password": False})

    def create(item):
        owner, name = item
        path = f"/repos/{owner}/{name}"
        api.call("POST", f"/admin/users/{owner}/repos", json={"name": name, "auto_init": True})
        files = {f"src/module_{n}.txt": _content(f"{name}-{n}", 4000).hex().encode() for n in range(6)}
        files["donnees/mesures.bin"] = _content(name, 300_000)
        for number, (file, body) in enumerate(files.items()):
            change = {"operation": "create", "path": file, "content": base64.b64encode(body).decode()}
            api.call("POST", f"{path}/contents", json={"files": [change], "message": f"Ajout {number + 1}"})
        for number in range(ISSUES):
            issue = {"title": f"Ticket {number + 1} de {name}", "body": f"Description fictive {number + 1}"}
            api.call("POST", f"{path}/issues", json=issue)
        release = api.call("POST", f"{path}/releases", json={"tag_name": "v1.0", "name": "Version 1.0"})
        body = _content(f"{name}-archive", ATTACHMENT_BYTES)
        api.call("POST", f"{path}/releases/{release['id']}/assets?name=archive.bin", files={"attachment": body})

    storage.parallel(create, REPOSITORIES)
    reference = {
        "created_at": iso(utcnow()),
        "users": api.count("/admin/users"),
        "repositories": {f"{owner}/{name}": describe(api, f"{owner}/{name}") for owner, name in REPOSITORIES},
    }
    # La référence vit avec les sauvegardes : elle reste disponible depuis un poste neuf.
    key = f"reference/{utcnow():%Y%m%d%H%M%S}.json"
    storage.client("writer").put_object(
        Bucket=settings()["backup_bucket"], Key=key, Body=json.dumps(reference, indent=2).encode()
    )
    return reference


def clone(api: Forgejo, repository: str) -> dict:
    """Clone un dépôt, vérifie ses objets Git et calcule les empreintes de ses fichiers."""
    target = pathlib.Path(tempfile.mkdtemp(prefix="phoenix-clone-"))
    try:
        run(["git", "-c", api.git_header, "clone", "--quiet", f"{api.url}/{repository}.git", str(target)])
        run(["git", "-C", str(target), "fsck", "--full", "--strict"])
        head = run(["git", "-C", str(target), "rev-parse", "HEAD"], check=False).stdout.strip()
        tracked = run(["git", "-C", str(target), "ls-files", "-z"]).stdout.split("\0")
        files = {name: hashlib.sha256((target / name).read_bytes()).hexdigest() for name in tracked if name}
        return {"head": head, "files": files}
    finally:
        shutil.rmtree(target, ignore_errors=True)


def describe(api: Forgejo, repository: str) -> dict:
    """Empreinte complète d'un dépôt de référence."""
    releases = api.call("GET", f"/repos/{repository}/releases")
    attachments = {
        f"{release['tag_name']}/{asset['name']}": hashlib.sha256(
            api.download(asset["browser_download_url"])
        ).hexdigest()
        for release in releases
        for asset in release["assets"]
    }
    issues = api.count(f"/repos/{repository}/issues", state="all", type="issues")
    return clone(api, repository) | {"issues": issues, "attachments": attachments}


def add_activity(cluster: str) -> str:
    """Crée un petit dépôt après la dernière sauvegarde, pour rendre visible l'écart base/fichiers."""
    name = f"activite-{utcnow():%Y%m%d%H%M%S}"
    Forgejo(cluster).call("POST", "/admin/users/alice/repos", json={"name": name, "auto_init": True})
    return name
