"""Send email from Veyro's own Gmail account.

Used for applications, the demo company's replies and support requests.
Two ways to send, configured in backend/.env:

1. Gmail API over HTTPS (works on hosts that block SMTP, such as Render's
   free plan). Run scripts/gmail_token.py once to get the refresh token:

       GMAIL_CLIENT_ID=...
       GMAIL_CLIENT_SECRET=...
       GMAIL_REFRESH_TOKEN=...

2. SMTP with a Google app password (used when the Gmail API isn't set up,
   or if it fails):

       SMTP_USER=veyroai.dev@gmail.com
       SMTP_PASSWORD=<16-character Google app password>

SMTP_USER is also the From address for the Gmail API. Without either, nothing
is emailed; messages still appear in Veyro's Messages.
"""

from __future__ import annotations

import base64
from email.message import EmailMessage
from email.utils import formataddr
import logging
from pathlib import Path
import smtplib
import threading
import time
from typing import Optional

import httpx

from app.env import env_value

logger = logging.getLogger("veyro.mailer")

_TOKEN_URL = "https://oauth2.googleapis.com/token"
_SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
_token_lock = threading.Lock()
_token: dict = {"value": "", "expires": 0.0}


def _user() -> str:
    return env_value("SMTP_USER").strip()


def _api_configured() -> bool:
    return all(env_value(k).strip() for k in ("GMAIL_CLIENT_ID", "GMAIL_CLIENT_SECRET", "GMAIL_REFRESH_TOKEN"))


def _smtp_configured() -> bool:
    return bool(_user() and env_value("SMTP_PASSWORD").strip())


def is_configured() -> bool:
    return _api_configured() or _smtp_configured()


def _access_token() -> str:
    """A Gmail API access token, refreshed shortly before it expires."""
    with _token_lock:
        if _token["value"] and time.time() < _token["expires"] - 60:
            return _token["value"]
        resp = httpx.post(
            _TOKEN_URL,
            data={
                "client_id": env_value("GMAIL_CLIENT_ID"),
                "client_secret": env_value("GMAIL_CLIENT_SECRET"),
                "refresh_token": env_value("GMAIL_REFRESH_TOKEN"),
                "grant_type": "refresh_token",
            },
            timeout=20,
        )
        if resp.status_code != 200:
            # e.g. invalid_grant: the refresh token was revoked or expired.
            raise RuntimeError(f"token refresh failed ({resp.status_code}): {resp.text[:200]}")
        data = resp.json()
        _token["value"] = data["access_token"]
        _token["expires"] = time.time() + int(data.get("expires_in", 3600))
        return _token["value"]


def _send_via_api(msg: EmailMessage) -> None:
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
    resp = httpx.post(
        _SEND_URL,
        headers={"Authorization": f"Bearer {_access_token()}"},
        json={"raw": raw},
        timeout=30,
    )
    if resp.status_code == 401:
        _token["value"] = ""  # stale token: refresh once and retry
        resp = httpx.post(
            _SEND_URL,
            headers={"Authorization": f"Bearer {_access_token()}"},
            json={"raw": raw},
            timeout=30,
        )
    if resp.status_code >= 300:
        raise RuntimeError(f"Gmail API send failed ({resp.status_code}): {resp.text[:200]}")


def _send_via_smtp(msg: EmailMessage) -> None:
    host = env_value("SMTP_HOST") or "smtp.gmail.com"
    port = int(env_value("SMTP_PORT") or 587)
    with smtplib.SMTP(host, port, timeout=20) as smtp:
        smtp.starttls()
        smtp.login(_user(), env_value("SMTP_PASSWORD").strip().replace(" ", ""))
        smtp.send_message(msg)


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
    domain = to.split("@")[-1]
    if _api_configured():
        for attempt in (1, 2):
            try:
                _send_via_api(msg)
                return True
            except httpx.TransportError as exc:  # dropped connection: try once more
                logger.warning("Gmail API: network error (attempt %s) sending to %s: %s", attempt, domain, exc)
            except (httpx.HTTPError, RuntimeError, KeyError, ValueError) as exc:
                logger.warning("Gmail API: email to %s not sent: %s", domain, exc)
                break
    if _smtp_configured():
        try:
            _send_via_smtp(msg)
            return True
        except (smtplib.SMTPException, OSError, ValueError) as exc:
            logger.warning("SMTP: email to %s not sent: %s", domain, type(exc).__name__)
    return False
