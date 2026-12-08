"""Two users on one database never see each other's data.

Runs on a temporary SQLite file by default. Set TEST_DATABASE_URL to a
throwaway Postgres database (e.g. a local one, or a Supabase branch) to run
the same checks there; the schema is built with the real Alembic migrations.
"""

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.database import (  # noqa: E402
    UserScopeError,
    _alembic_config,
    bind_user,
    get_current_user_id,
    get_db,
)
from app.main import create_app  # noqa: E402
from app.models import (  # noqa: E402
    Conversation,
    JobApplication,
    KnowledgeChunk,
    Resume,
    UserMemory,
    UserProfile,
)
from app.services.ai_provider import AIService  # noqa: E402
from app.services.rag_service import RAGService  # noqa: E402
from app.services.retrieval_service import RetrievalService  # noqa: E402
from tests.support import fake_embeddings, user_sessionmaker  # noqa: E402

ALICE, BOB = 1, 2


def _now():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc)


class TestMultiUserIsolation(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        url = os.getenv("TEST_DATABASE_URL", "").strip()
        if url:
            url = url.replace("postgresql://", "postgresql+psycopg://", 1)
            self.engine = create_engine(url, connect_args={"prepare_threshold": None})
            with self.engine.begin() as conn:
                conn.execute(text("DROP SCHEMA public CASCADE"))
                conn.execute(text("CREATE SCHEMA public"))
        else:
            db_file = Path(self.temp_dir.name) / "multi.db"
            self.engine = create_engine(
                f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False}
            )
        # Build the schema with the real migrations, as production does.
        from alembic import command

        config = _alembic_config()
        with self.engine.begin() as conn:
            config.attributes["connection"] = conn
            command.upgrade(config, "head")

        self.alice = user_sessionmaker(self.engine, ALICE)
        self.bob = user_sessionmaker(self.engine, BOB)
        self.rag = RAGService(
            session_factory=self.alice,
            embedding_service=fake_embeddings(),
            uploads_dir=Path(self.temp_dir.name) / "uploads",
        )

        for factory, who in ((self.alice, "Alice"), (self.bob, "Bob")):
            db = factory()
            resume = Resume(
                filename=f"{who}.pdf",
                extracted_text=f"{who} resume. Skills: Python FastAPI Docker {who.lower()}only",
            )
            db.add_all(
                [
                    resume,
                    UserMemory(category="skill", memory=f"{who} knows Kubernetes"),
                    JobApplication(
                        title="Backend Engineer",
                        source_url="https://jobs.example.com/1",  # same job for both users
                        status="applied",
                        created_at=_now(),
                        updated_at=_now(),
                    ),
                    Conversation(title=f"{who}'s chat", created_at=_now(), updated_at=_now()),
                    UserProfile(name=who, updated_at=_now()),
                ]
            )
            db.commit()
            db.refresh(resume)
            self.rag.index_resume(resume)
            db.close()

    def tearDown(self) -> None:
        self.engine.dispose()
        self.temp_dir.cleanup()

    def test_queries_only_return_the_sessions_user(self) -> None:
        for factory, who in ((self.alice, "Alice"), (self.bob, "Bob")):
            db = factory()
            try:
                self.assertEqual([r.filename for r in db.query(Resume).all()], [f"{who}.pdf"])
                self.assertEqual(db.query(UserMemory).count(), 1)
                self.assertEqual(db.query(KnowledgeChunk).count(), 1)
                self.assertEqual(db.query(JobApplication).count(), 1)
                self.assertEqual(db.query(UserProfile).one().name, who)
                self.assertEqual(db.query(Conversation).one().title, f"{who}'s chat")
                self.assertTrue(all(c.user_id == db.info["user_id"] for c in db.query(KnowledgeChunk)))
            finally:
                db.close()

    def test_by_id_lookups_cannot_reach_another_users_row(self) -> None:
        bob = self.bob()
        alice = self.alice()
        try:
            alices_resume_id = alice.query(Resume.id).scalar()
            self.assertIsNone(bob.query(Resume).filter(Resume.id == alices_resume_id).first())
            # Bulk update/delete are filtered too.
            bob.query(Resume).filter(Resume.id == alices_resume_id).delete(synchronize_session=False)
            bob.commit()
            self.assertIsNotNone(alice.query(Resume).filter(Resume.id == alices_resume_id).first())
        finally:
            bob.close()
            alice.close()

    def test_unbound_session_is_refused(self) -> None:
        db = Session(self.engine)
        try:
            with self.assertRaises(UserScopeError):
                db.query(Resume).all()
            with self.assertRaises(UserScopeError):
                db.query(Resume).count()  # count() wraps the query in a subquery
            db.add(UserMemory(category="skill", memory="orphan"))
            with self.assertRaises(UserScopeError):
                db.commit()
        finally:
            db.close()

    def test_search_returns_only_the_users_chunks(self) -> None:
        retrieval = RetrievalService(self.rag)
        with self.assertRaises(UserScopeError):
            retrieval.search("Python FastAPI Docker")
        alice_hits = retrieval.for_user(ALICE).search("aliceonly bobonly Python", min_relevance=0.0)
        bob_hits = retrieval.for_user(BOB).search("aliceonly bobonly Python", min_relevance=0.0)
        self.assertTrue(alice_hits and bob_hits)
        self.assertTrue(all("Alice" in h.text for h in alice_hits))
        self.assertTrue(all("Bob" in h.text for h in bob_hits))

    def test_deleting_an_index_source_only_touches_the_users_chunks(self) -> None:
        db = self.alice()
        alices_resume_id = db.query(Resume.id).scalar()
        db.close()
        self.assertEqual(self.rag.delete_source("resume", alices_resume_id, user_id=BOB), 0)
        self.assertGreater(self.rag.delete_source("resume", alices_resume_id, user_id=ALICE), 0)

    def test_api_requests_see_only_the_current_users_data(self) -> None:
        app = create_app(rag_service=self.rag)
        app.state.ai_service = MagicMock(spec=AIService)
        current = {"user": ALICE}

        def override_db():
            db = bind_user(Session(self.engine), current["user"])
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user_id] = lambda: current["user"]
        with TestClient(app) as client:
            self.assertEqual([r["filename"] for r in client.get("/resumes").json()], ["Alice.pdf"])
            self.assertEqual(client.get("/profile").json()["name"], "Alice")
            convos = client.get("/conversations").json()
            self.assertEqual([c["title"] for c in convos], ["Alice's chat"])
            alices_convo = convos[0]["id"]

            current["user"] = BOB
            self.assertEqual([r["filename"] for r in client.get("/resumes").json()], ["Bob.pdf"])
            self.assertEqual(client.get(f"/conversations/{alices_convo}").status_code, 404)
            hits = client.post("/rag/search", json={"query": "aliceonly Python", "min_relevance": 0.0}).json()
            self.assertTrue(all(h["filename"] == "Bob.pdf" for h in hits["results"]))


if __name__ == "__main__":
    unittest.main()
