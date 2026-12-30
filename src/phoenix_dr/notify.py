"""Alertes par e-mail et petites requêtes réseau associées."""

import smtplib
from email.message import EmailMessage

import requests

from . import secrets
from .config import PhoenixError, settings


def send(subject: str, body: str) -> None:
    values = settings()
    if not values["smtp_host"] or not values["alert_to"]:
        raise PhoenixError("Alerte impossible : définir smtp_host et alert_to dans config/local.yml.")
    message = EmailMessage()
    message["Subject"], message["From"], message["To"] = (
        f"[phoenix-dr] {subject}",
        values["alert_from"],
        values["alert_to"],
    )
    message.set_content(body)
    vault = secrets.recovery()
    try:
        with smtplib.SMTP(values["smtp_host"], int(values["smtp_port"]), timeout=30) as server:
            if values["smtp_starttls"]:
                server.starttls()
            if vault.get("smtp_user"):
                server.login(vault["smtp_user"], vault["smtp_password"])
            server.send_message(message)
    except (OSError, smtplib.SMTPException) as error:
        raise PhoenixError(f"Alerte non envoyée : {error}") from error


def mailpit_messages(host: str) -> list[dict] | None:
    try:
        return requests.get(f"http://{host}:8025/api/v1/messages", timeout=5).json()["messages"]
    except requests.RequestException:
        return None


def refuses_plain_http(endpoint: str) -> bool:
    """Vrai si le stockage ne sert rien sans TLS."""
    try:
        answer = requests.get(endpoint.replace("https://", "http://"), timeout=5, allow_redirects=False)
    except requests.RequestException:
        return True
    return answer.status_code >= 400
