"""The mailer sends through the Gmail API when it is set up, else SMTP."""

import base64
import email
import unittest
from unittest import mock

import app.services.mailer as mailer


class _Resp:
    def __init__(self, status, data=None):
        self.status_code = status
        self._data = data or {}
        self.text = str(self._data)

    def json(self):
        return self._data


def _env(values):
    return lambda name, default="": values.get(name, default)


API_ENV = {
    "GMAIL_CLIENT_ID": "id",
    "GMAIL_CLIENT_SECRET": "secret",
    "GMAIL_REFRESH_TOKEN": "refresh",
    "SMTP_USER": "veyro@example.com",
}


class MailerTests(unittest.TestCase):
    def setUp(self):
        mailer._token.update(value="", expires=0.0)

    def test_gmail_api_sends_raw_message_with_attachment(self):
        calls = []

        def fake_post(url, **kwargs):
            calls.append((url, kwargs))
            if url == mailer._TOKEN_URL:
                return _Resp(200, {"access_token": "tok", "expires_in": 3600})
            return _Resp(200, {"id": "m1"})

        with mock.patch.object(mailer, "env_value", _env(API_ENV)), \
                mock.patch.object(mailer.httpx, "post", fake_post), \
                mock.patch.object(mailer, "_send_via_smtp") as smtp:
            ok = mailer.real_send_email(
                "hr@company.com", "Application", "Hello",
                from_name="Asha via Veyro", reply_to="asha@example.com",
                cc="asha@example.com", attachment_bytes=b"%PDF-1.4", attachment_name="Asha.pdf",
            )
        self.assertTrue(ok)
        smtp.assert_not_called()
        self.assertEqual(calls[0][0], mailer._TOKEN_URL)
        send_url, kwargs = calls[1]
        self.assertEqual(send_url, mailer._SEND_URL)
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer tok")
        msg = email.message_from_bytes(base64.urlsafe_b64decode(kwargs["json"]["raw"]))
        self.assertIn("Asha via Veyro", msg["From"])
        self.assertIn("veyro@example.com", msg["From"])
        self.assertEqual(msg["Reply-To"], "asha@example.com")
        self.assertEqual(msg["Cc"], "asha@example.com")
        names = [part.get_filename() for part in msg.walk() if part.get_filename()]
        self.assertEqual(names, ["Asha.pdf"])

    def test_access_token_is_reused(self):
        posts = []

        def fake_post(url, **kwargs):
            posts.append(url)
            if url == mailer._TOKEN_URL:
                return _Resp(200, {"access_token": "tok", "expires_in": 3600})
            return _Resp(200)

        with mock.patch.object(mailer, "env_value", _env(API_ENV)), \
                mock.patch.object(mailer.httpx, "post", fake_post):
            self.assertTrue(mailer.real_send_email("a@x.com", "s", "b"))
            self.assertTrue(mailer.real_send_email("b@x.com", "s", "b"))
        self.assertEqual(posts.count(mailer._TOKEN_URL), 1)

    def test_falls_back_to_smtp_when_api_fails(self):
        env = dict(API_ENV, SMTP_PASSWORD="app-password")
        with mock.patch.object(mailer, "env_value", _env(env)), \
                mock.patch.object(mailer.httpx, "post", return_value=_Resp(400, {"error": "invalid_grant"})), \
                mock.patch.object(mailer, "_send_via_smtp") as smtp:
            self.assertTrue(mailer.real_send_email("a@x.com", "s", "b"))
        smtp.assert_called_once()

    def test_retries_once_after_dropped_connection(self):
        attempts = []

        def fake_post(url, **kwargs):
            if url == mailer._TOKEN_URL:
                return _Resp(200, {"access_token": "tok", "expires_in": 3600})
            attempts.append(url)
            if len(attempts) == 1:
                raise mailer.httpx.ConnectError("connection reset")
            return _Resp(200)

        with mock.patch.object(mailer, "env_value", _env(API_ENV)), \
                mock.patch.object(mailer.httpx, "post", fake_post):
            self.assertTrue(mailer.real_send_email("a@x.com", "s", "b"))
        self.assertEqual(len(attempts), 2)

    def test_not_configured_sends_nothing(self):
        with mock.patch.object(mailer, "env_value", _env({})), \
                mock.patch.object(mailer.httpx, "post") as post:
            self.assertFalse(mailer.is_configured())
            self.assertFalse(mailer.real_send_email("a@x.com", "s", "b"))
        post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
