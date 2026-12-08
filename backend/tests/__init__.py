"""Backend tests.

backend/.env may turn sign-in on (SUPABASE_URL). Tests run as the local user
unless a test enables sign-in itself (see test_auth.py).
"""

import app.auth as _auth

_auth.auth_enabled = lambda: False
