"""Send alerts. The console is always on; Slack and email switch on when .env configures them."""

import logging
import os
import smtplib
import ssl
import time
from collections.abc import Callable
from datetime import UTC, datetime
from email.message import EmailMessage

import httpx

from .incidents import format_duration

log = logging.getLogger("monitor.alerts")

ATTEMPTS = 3


def alert_text(incident: dict) -> str:
    started = datetime.fromtimestamp(incident["started_at"], UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
    if incident["event"] == "open":
        return f"[DOWN] {incident['monitor']}: {incident['cause']} (failing since {started})"
    duration = format_duration(incident["resolved_at"] - incident["started_at"])
    return f"[RECOVERED] {incident['monitor']}: back to normal after {duration}"


def send_console(text: str) -> None:
    log.warning(text)


def send_slack(text: str) -> None:
    # Slack asks for these three characters to be escaped, which also stops links and mentions.
    safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    reply = httpx.post(os.environ["SLACK_WEBHOOK_URL"], json={"text": safe}, timeout=10)
    if reply.status_code != 200:
        raise RuntimeError(f"Slack answered HTTP {reply.status_code}")


def send_email(text: str) -> None:
    message = EmailMessage()
    message["Subject"] = " ".join(text.split())[:150]
    message["From"] = os.environ["ALERT_EMAIL_FROM"]
    message["To"] = os.environ["ALERT_EMAIL_TO"]
    message.set_content(text)
    host, port = os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT") or 587)
    with smtplib.SMTP(host, port, timeout=10) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        if os.environ.get("SMTP_USER"):
            smtp.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
        smtp.send_message(message)


def active_channels() -> dict[str, Callable[[str], None]]:
    channels = {"console": send_console}
    if os.environ.get("SLACK_WEBHOOK_URL"):
        channels["slack"] = send_slack
    if all(os.environ.get(k) for k in ("SMTP_HOST", "ALERT_EMAIL_FROM", "ALERT_EMAIL_TO")):
        channels["email"] = send_email
    return channels


def deliver(send: Callable[[str], None], text: str, wait_seconds: float = 2) -> tuple[bool, str]:
    """Try a few times. Returns (delivered, detail) so a failure is recorded, not raised."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            send(text)
            return True, f"sent on attempt {attempt}"
        except Exception as error:
            # Only the error type: the message can contain the webhook URL, which is a secret.
            reason = type(error).__name__
            log.error("Alert attempt %d of %d failed: %s", attempt, ATTEMPTS, reason)
            if attempt < ATTEMPTS:
                time.sleep(wait_seconds * attempt)
    return False, f"gave up after {ATTEMPTS} attempts: {reason}"
