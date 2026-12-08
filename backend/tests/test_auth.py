"""Sign-in: Supabase tokens are verified and each person gets their own data."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from fastapi import Depends  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
import jwt  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app import auth  # noqa: E402
from app.database import _alembic_config, bind_user, get_current_user_id, get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Resume, User  # noqa: E402
from app.services.ai_provider import AIService  # noqa: E402
from app.services.rag_service import RAGService  # noqa: E402
from tests.support import fake_embeddings  # noqa: E402

SUPABASE = "https://example-project.supabase.co"
ISSUER = f"{SUPABASE}/auth/v1"
PRIVATE_KEY = ec.generate_private_key(ec.SECP256R1())
OTHER_KEY = ec.generate_private_key(ec.SECP256R1())


def make_token(sub: str, email: str, *, key=PRIVATE_KEY, issuer=ISSUER, expires_in=3600, name=None) -> str:
    now = datetime.now(timezone.utc)
    claims = {
        "sub": sub,
        "email": email,
        "aud": "authenticated",
        "iss": issuer,
        "iat": now,
        "exp": now + timedelta(seconds=expires_in),
        "user_metadata": {"full_name": name} if name else {},
    }
    return jwt.encode(claims, key, algorithm="ES256", headers={"kid": "test-key"})


class TestSignIn(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        db_file = Path(self.temp_dir.name) / "auth.db"
        self.engine = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
        from alembic import command

        config = _alembic_config()
        with self.engine.begin() as conn:
            config.attributes["connection"] = conn
            command.upgrade(config, "head")
        # Data created before sign-in belongs to the local user 1.
        with bind_user(Session(self.engine), 1) as db:
            db.add(Resume(filename="owner.pdf", extracted_text="Owner resume Python"))
            db.commit()

        auth._subject_cache.clear()
        jwks = MagicMock()
        jwks.get_signing_key_from_jwt.return_value = MagicMock(key=PRIVATE_KEY.public_key())
        self.patches = [
            patch.object(auth, "auth_enabled", lambda: True),
            patch.object(auth, "supabase_url", lambda: SUPABASE),
            patch.object(auth, "_jwks_client", lambda: jwks),
            patch("app.database.SessionLocal", lambda: Session(self.engine)),
            patch.object(auth, "env_value", lambda name, default="": "owner@example.com" if name == "OWNER_EMAIL" else default),
        ]
        for p in self.patches:
            p.start()

        rag = RAGService(session_factory=lambda: Session(self.engine), embedding_service=fake_embeddings())
        self.app = create_app(rag_service=rag)
        self.app.state.ai_service = MagicMock(spec=AIService)

        def override_db(user_id: int = Depends(get_current_user_id)):
            db = bind_user(Session(self.engine), user_id)
            try:
                yield db
            finally:
                db.close()

        self.app.dependency_overrides[get_db] = override_db
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        for p in reversed(self.patches):
            p.stop()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def _get(self, path, token=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return self.client.get(path, headers=headers)

    def test_requests_without_a_valid_token_are_refused(self) -> None:
        self.assertEqual(self._get("/resumes").status_code, 401)
        self.assertEqual(self._get("/resumes", "not-a-jwt").status_code, 401)
        expired = make_token("u-1", "a@example.com", expires_in=-10)
        self.assertEqual(self._get("/resumes", expired).status_code, 401)
        wrong_issuer = make_token("u-1", "a@example.com", issuer="https://evil.example/auth/v1")
        self.assertEqual(self._get("/resumes", wrong_issuer).status_code, 401)
        self.assertEqual(self.client.get("/health").status_code, 200)

    def test_token_signed_with_another_key_is_refused(self) -> None:
        forged = make_token("u-1", "a@example.com", key=OTHER_KEY)
        self.assertEqual(self._get("/resumes", forged).status_code, 401)

    def test_owner_takes_over_local_data_and_others_start_empty(self) -> None:
        owner = make_token("owner-sub", "Owner@Example.com", name="Owner Name")
        stranger = make_token("stranger-sub", "someone@example.com")

        self.assertEqual([r["filename"] for r in self._get("/resumes", owner).json()], ["owner.pdf"])
        me = self._get("/me", owner).json()
        self.assertEqual((me["id"], me["email"], me["name"], me["auth_enabled"]), (1, "owner@example.com", "Owner Name", True))

        self.assertEqual(self._get("/resumes", stranger).json(), [])
        stranger_me = self._get("/me", stranger).json()
        self.assertNotEqual(stranger_me["id"], 1)

        # The same person signing in again maps to the same user.
        auth._subject_cache.clear()
        again = make_token("stranger-sub", "someone@example.com")
        self.assertEqual(self._get("/me", again).json()["id"], stranger_me["id"])
        with Session(self.engine) as db:
            self.assertEqual(db.query(User).count(), 2)

    def test_someone_else_cannot_claim_the_local_data(self) -> None:
        intruder = make_token("intruder-sub", "intruder@example.com")
        self.assertEqual(self._get("/resumes", intruder).json(), [])
        with Session(self.engine) as db:
            self.assertIsNone(db.get(User, 1).auth_subject)


if __name__ == "__main__":
    unittest.main()
