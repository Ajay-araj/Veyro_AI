"""Sign-in: verify Supabase access tokens and map each person to a users row.

Sign-in is on when SUPABASE_URL is set in backend/.env. The browser signs in
with Supabase (Google) and sends its access token as "Authorization: Bearer".
The token is a JWT signed with the project's key (ES256); its public keys are
fetched from Supabase's JWKS endpoint, so no secret is stored here.

With SUPABASE_URL unset, every request is the built-in local user (id 1), as
before sign-in existed.

The first time the person whose email is OWNER_EMAIL signs in, they take over
user 1, so data created before sign-in stays theirs.
"""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import threading
from typing import Dict, Optional

import jwt
from fastapi import HTTPException, Request, status
from sqlalchemy.exc import IntegrityError

from app.env import env_value

logger = logging.getLogger("veyro.auth")

_jwks_clients: Dict[str, jwt.PyJWKClient] = {}
_subject_cache: Dict[str, int] = {}
_lock = threading.Lock()


def supabase_url() -> str:
    return env_value("SUPABASE_URL").rstrip("/")


def auth_enabled() -> bool:
    return bool(supabase_url())


def _issuer() -> str:
    return f"{supabase_url()}/auth/v1"


def _jwks_client() -> jwt.PyJWKClient:
    url = f"{_issuer()}/.well-known/jwks.json"
    with _lock:
        client = _jwks_clients.get(url)
        if client is None:
            client = jwt.PyJWKClient(url, cache_keys=True, lifespan=3600, timeout=10)
            _jwks_clients[url] = client
        return client


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def verify_token(token: str) -> dict:
    """Return the token's claims, or raise 401."""
    try:
        signing_key = _jwks_client().get_signing_key_from_jwt(token)
        return jwt.decode(
            token,
            signing_key.key,
            algorithms=["ES256", "RS256"],
            audience="authenticated",
            issuer=_issuer(),
            options={"require": ["exp", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise _unauthorized("Your session expired. Please sign in again.") from exc
    except jwt.PyJWKClientConnectionError as exc:
        logger.warning("Could not fetch Supabase signing keys: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Sign-in service is unreachable. Try again shortly.",
        ) from exc
    except jwt.PyJWTError as exc:
        raise _unauthorized("Invalid sign-in token. Please sign in again.") from exc


def _user_for_claims(claims: dict) -> int:
    """Find or create the users row for a verified token."""
    from app.database import LOCAL_USER_ID, SessionLocal, allow_all_users
    from app.models import User

    subject = str(claims["sub"])
    cached = _subject_cache.get(subject)
    if cached is not None:
        return cached

    email = (claims.get("email") or "").strip().lower() or None
    meta = claims.get("user_metadata") or {}
    name = (meta.get("full_name") or meta.get("name") or "").strip() or None
    owner_email = env_value("OWNER_EMAIL").strip().lower()

    db = allow_all_users(SessionLocal())
    try:
        for _attempt in range(2):
            user = db.query(User).filter(User.auth_subject == subject).first()
            if user is None and owner_email and email == owner_email:
                local = db.get(User, LOCAL_USER_ID)
                if local is not None and local.auth_subject is None:
                    user = local  # the owner takes over the pre-sign-in data
                    user.auth_subject = subject
            if user is None:
                user = User(auth_subject=subject, created_at=datetime.now(timezone.utc))
                db.add(user)
            if email and user.email != email:
                user.email = email
            if name and not user.name:
                user.name = name
            try:
                db.commit()
                break
            except IntegrityError:
                # Another request created this user at the same moment; reload it.
                db.rollback()
        else:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Please retry.")
        _subject_cache[subject] = user.id
        return user.id
    finally:
        db.close()


def user_id_for_token(token: Optional[str]) -> int:
    """The signed-in user's id for a bare token (the local user when auth is off)."""
    from app.database import LOCAL_USER_ID

    if not auth_enabled():
        return LOCAL_USER_ID
    token = (token or "").strip()
    if not token:
        raise _unauthorized("Please sign in.")
    return _user_for_claims(verify_token(token))


def resolve_user_id(request: Request) -> int:
    if not auth_enabled():
        return user_id_for_token(None)
    header = request.headers.get("authorization") or ""
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise _unauthorized("Please sign in.")
    return user_id_for_token(token)
