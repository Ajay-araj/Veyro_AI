"""Send email from Veyro's own Gmail account (SMTP with a Google app password).

Used for the demo company's replies and for support requests. Configure in
backend/.env:

    SMTP_USER=veyroai.dev@gmail.com
    SMTP_PASSWORD=<16-character Google app password>

Without them nothing is emailed; messages still appear in Veyro's Messages.
"""

from __future__ import annotations

from email.message import EmailMessage
from email.utils import formataddr
import logging
from pathlib import Path
import smtplib
from typing import Optional

from app.env import env_value

logger = logging.getLogger("veyro.mailer")


def _user() -> str:
    return env_value("SMTP_USER").strip()


def is_configured() -> bool:
    return bool(_user() and env_value("SMTP_PASSWORD").strip())


def support_email() -> str:
    """Where support requests go, and the contact address shown in the app."""
    return (env_value("SUPPORT_EMAIL") or _user()).strip()


def demo_company_email() -> str:
    """The demo companies' inbox: demo applications are emailed here."""
    return (env_value("DEMO_COMPANY_EMAIL") or _user()).strip()


def send_email(
    to: str,
    subject: str,
    body: str,
    *,
    from_name: str = "Veyro AI",
    reply_to: Optional[str] = None,
    cc: Optional[str] = None,
    attachment_path: Optional[Path] = None,
    attachment_bytes: Optional[bytes] = None,
    attachment_name: Optional[str] = None,
) -> bool:
    """Send a plain-text email (optionally with one PDF attached). True if Gmail accepted it."""
    if not is_configured() or not (to or "").strip():
        return False
    msg = EmailMessage()
    msg["From"] = formataddr((from_name, _user()))
    msg["To"] = to.strip()
    msg["Subject"] = subject
    if reply_to:
        msg["Reply-To"] = reply_to
    if cc and cc.strip().lower() != to.strip().lower():
        msg["Cc"] = cc.strip()
    msg.set_content(body)
    data = attachment_bytes if attachment_bytes is not None else (
        attachment_path.read_bytes() if attachment_path is not None else None
    )
    if data is not None:
        msg.add_attachment(
            data,
            maintype="application",
            subtype="pdf",
            filename=attachment_name or (attachment_path.name if attachment_path else "Resume.pdf"),
        )
    try:
        host = env_value("SMTP_HOST") or "smtp.gmail.com"
        port = int(env_value("SMTP_PORT") or 587)
        with smtplib.SMTP(host, port, timeout=20) as smtp:
            smtp.starttls()
            smtp.login(_user(), env_value("SMTP_PASSWORD").strip().replace(" ", ""))
            smtp.send_message(msg)
        return True
    except (smtplib.SMTPException, OSError, ValueError) as exc:
        logger.warning("Email to %s not sent: %s", to.split("@")[-1], type(exc).__name__)
        return False
