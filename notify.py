"""Send a report by Gmail SMTP, or save it as an .eml file when email isn't configured.

Credentials come from environment variables (GitHub Actions secrets) or, locally, from the
git-ignored config.local.toml:

    GMAIL_USER / [email] user            the Gmail address that sends
    GMAIL_APP_PASSWORD / [email] app_password   a Google app password (not your login password)
    REPORT_TO / [email] to               where reports go (comma-separated for several)
"""

import os
import smtplib
from email.message import EmailMessage
from pathlib import Path

from extract import load_config


def email_settings() -> dict:
    local = load_config().get("email", {})
    return {
        "user": os.environ.get("GMAIL_USER") or local.get("user"),
        "password": os.environ.get("GMAIL_APP_PASSWORD") or local.get("app_password"),
        "to": os.environ.get("REPORT_TO") or local.get("to"),
    }


def build(subject: str, html: str, sender: str, to: str, attachments: list[Path]) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, sender, to
    msg.set_content("This report is HTML; open it in an email client that shows HTML.")
    msg.add_alternative(html, subtype="html")
    for path in attachments:
        msg.add_attachment(path.read_bytes(), maintype="text", subtype="csv", filename=path.name)
    return msg


def send(subject: str, html: str, attachments: list[Path], fallback_path: Path, dry_run: bool = False) -> str:
    """Returns what happened, for the log."""
    s = email_settings()
    if dry_run or not all(s.values()):
        msg = build(subject, html, s["user"] or "reports@example.invalid", s["to"] or "you@example.invalid", attachments)
        fallback_path.write_bytes(bytes(msg))
        why = "dry run" if dry_run else "email not configured"
        return f"{why}: saved {fallback_path.name}"
    msg = build(subject, html, s["user"], s["to"], attachments)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as smtp:
        smtp.login(s["user"], s["password"])
        smtp.send_message(msg)
    return f"sent '{subject}'"
