"""Backend tests.

backend/.env may turn sign-in on (SUPABASE_URL). Tests run as the local user
unless a test enables sign-in itself (see test_auth.py).
"""

import app.auth as _auth

_auth.auth_enabled = lambda: False

# Never send real email from tests, even when SMTP is set up in backend/.env.
import app.services.mailer as _mailer

_mailer.real_send_email = _mailer.send_email  # for test_mailer.py, with sending mocked
_mailer.send_email = lambda *args, **kwargs: False
