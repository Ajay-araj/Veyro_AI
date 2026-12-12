"""Get a Gmail API refresh token for Veyro's sending account (run once).

1. In Google Cloud Console, enable the Gmail API and create an OAuth client
   of type "Desktop app".
2. Put its ID and secret in backend/.env as GMAIL_CLIENT_ID and
   GMAIL_CLIENT_SECRET.
3. From the backend folder run:   venv\\Scripts\\python.exe scripts\\gmail_token.py
4. A browser opens: sign in as Veyro's Gmail (e.g. veyroai.dev@gmail.com) and
   allow "Send email on your behalf".
5. The script prints GMAIL_REFRESH_TOKEN=... : add that line to backend/.env
   and to the Render service's Environment.

The token can only send email (scope gmail.send). Keep it secret.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import sys
import urllib.parse
import webbrowser

import httpx
from dotenv import dotenv_values

SCOPE = "https://www.googleapis.com/auth/gmail.send"
ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


class _Handler(BaseHTTPRequestHandler):
    result: dict = {}

    def do_GET(self):  # noqa: N802 (http.server API)
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        _Handler.result = {k: v[0] for k, v in query.items()}
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        text = "Done. You can close this tab and go back to the terminal." if "code" in query else "Sign-in was not completed."
        self.wfile.write(f"<p style='font:16px sans-serif'>{text}</p>".encode())

    def log_message(self, *args):  # keep the terminal quiet
        pass


def main() -> int:
    values = dotenv_values(ENV_FILE)
    client_id = (values.get("GMAIL_CLIENT_ID") or "").strip()
    client_secret = (values.get("GMAIL_CLIENT_SECRET") or "").strip()
    if not client_id or not client_secret:
        print(f"Add GMAIL_CLIENT_ID and GMAIL_CLIENT_SECRET to {ENV_FILE} first.")
        return 1

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    redirect_uri = f"http://127.0.0.1:{server.server_port}"
    auth_url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": SCOPE,
            "access_type": "offline",
            "prompt": "consent",
        }
    )
    print("Opening the browser. Sign in as Veyro's Gmail account and allow sending.")
    print("If it doesn't open, paste this link into the browser:\n")
    print(auth_url + "\n")
    webbrowser.open(auth_url)
    server.handle_request()  # wait for Google's redirect

    result = _Handler.result
    if "code" not in result:
        print(f"Sign-in failed: {result.get('error', 'no code returned')}")
        return 1

    resp = httpx.post(
        "https://oauth2.googleapis.com/token",
        data={
            "code": result["code"],
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
        timeout=30,
    )
    data = resp.json()
    token = data.get("refresh_token")
    if not token:
        print(f"No refresh token returned: {data}")
        return 1
    print("Success. Add this line to backend/.env and to Render's Environment:\n")
    print(f"GMAIL_REFRESH_TOKEN={token}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
