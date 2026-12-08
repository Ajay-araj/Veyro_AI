"""Demo jobs and applications: kept apart from real data, with simulated company replies."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.database import Base, bind_user  # noqa: E402
from app.models import InboxMessage, JobApplication  # noqa: E402
from app.services import demo_data  # noqa: E402
from app.services.applications import ApplicationCreate, list_applications, record_application  # noqa: E402
from app.services.job_discovery import _record_to_schema  # noqa: E402


class TestDemoData(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(bind=self.engine)

    def session(self, user_id: int = 1) -> Session:
        return bind_user(Session(self.engine), user_id)

    def test_demo_jobs_are_stored_once_and_refreshed(self):
        db = self.session()
        first = demo_data.ensure_demo_jobs(db)
        again = demo_data.ensure_demo_jobs(db)
        self.assertEqual([r.id for r in first], [r.id for r in again])
        self.assertTrue(all(r.source == "demo" for r in again))
        db.close()

    def test_seeding_covers_every_stage_and_is_marked_demo(self):
        db = self.session()
        self.assertEqual(demo_data.seed_demo_applications(db, 1), 4)
        self.assertEqual(demo_data.seed_demo_applications(db, 1), 0)  # no duplicates
        apps = list_applications(db)
        self.assertEqual(sorted(a.status for a in apps), ["accepted", "applied", "interview", "rejected"])
        self.assertTrue(all(a.is_demo for a in apps))
        # The answered samples have their replies in Messages already.
        self.assertEqual(sorted(m.kind for m in db.query(InboxMessage).all()), ["interview", "reply"])
        db.close()

    def test_sending_a_demo_application_by_email_gets_a_reply(self):
        db = self.session()
        job = next(r for r in demo_data.ensure_demo_jobs(db) if r.source_url.endswith("brightpath-support"))
        record = record_application(
            db, _record_to_schema(job),
            ApplicationCreate(job_id=job.id, status="applied", applied_via="email", contact_email="me@x.com"),
        )
        self.assertTrue(record.is_demo)
        self.assertIsNotNone(record.reply_due_at)
        self.assertEqual(list_applications(db)[0].status, "applied")  # not yet

        record.reply_due_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
        reply = list_applications(db)[0]
        self.assertEqual(reply.status, "accepted")
        self.assertIn("BrightPath", reply.notes)
        # Selected for interview: a weekday, in person at the office, with an interviewer.
        self.assertEqual(reply.interview_mode, "in_person")
        self.assertIn("Infopark", reply.interview_place)
        self.assertLess(reply.interview_at.astimezone(demo_data.IST).weekday(), 5)
        self.assertGreater(reply.interview_at, datetime.now(timezone.utc) + timedelta(days=2))
        messages = db.query(InboxMessage).all()
        self.assertEqual(len(messages), 1)
        self.assertEqual((messages[0].kind, messages[0].direction), ("interview", "in"))
        self.assertIn("Date and time:", messages[0].body)
        self.assertEqual(list_applications(db)[0].status, "accepted")  # delivered once only
        self.assertEqual(db.query(InboxMessage).count(), 1)
        db.close()

    def test_clearing_demo_data_keeps_real_applications(self):
        db = self.session()
        demo_data.seed_demo_applications(db, 1)
        db.add(JobApplication(
            title="Real job", source_url="https://real.example/1", status="applied",
            created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
        ))
        db.commit()
        self.assertEqual(demo_data.clear_demo_applications(db), 4)
        self.assertEqual([a.title for a in list_applications(db)], ["Real job"])
        self.assertEqual(db.query(InboxMessage).count(), 0)
        db.close()

    def test_demo_data_is_per_user(self):
        alice, bob = self.session(1), self.session(2)
        demo_data.seed_demo_applications(alice, 1)
        self.assertEqual(list_applications(bob), [])
        self.assertEqual(demo_data.seed_demo_applications(bob, 2), 4)
        alice.close()
        bob.close()


if __name__ == "__main__":
    unittest.main()


class TestMessagesAndSupport(unittest.TestCase):
    def setUp(self) -> None:
        from datetime import datetime as _dt

        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from sqlalchemy.pool import StaticPool

        from app.database import get_current_user_id, get_db
        from app.models import User
        from app.routers import messages

        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(bind=self.engine)
        with Session(self.engine) as db:
            db.add(User(id=1, email="student@example.com", name="Student", created_at=_dt.now(timezone.utc)))
            db.commit()

        def override_db():
            db = bind_user(Session(self.engine), 1)
            try:
                yield db
            finally:
                db.close()

        app = FastAPI()
        app.include_router(messages.router)
        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user_id] = lambda: 1
        self.messages = messages
        self.client = TestClient(app)

    def test_support_request_is_emailed_and_kept_in_messages(self):
        from unittest.mock import patch

        sent = {}

        def fake_send(to, subject, body, **kwargs):
            sent.update(to=to, subject=subject, reply_to=kwargs.get("reply_to"))
            return True

        with patch.object(self.messages.mailer, "support_email", return_value="help@veyro.test"), \
                patch.object(self.messages.mailer, "is_configured", return_value=True), \
                patch.object(self.messages.mailer, "send_email", side_effect=fake_send):
            res = self.client.post("/support", json={
                "category": "technical", "subject": "Mic not working",
                "message": "The microphone button does nothing on my laptop.",
            })
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(sent["to"], "help@veyro.test")
        self.assertEqual(sent["reply_to"], "student@example.com")  # the team replies to the user
        self.assertIn("Technical problem", sent["subject"])
        inbox = self.client.get("/messages").json()
        self.assertEqual(sorted(m["direction"] for m in inbox), ["in", "out"])  # request + acknowledgement
        self.assertEqual(self.client.get("/messages/unread-count").json()["unread"], 1)
        ack = next(m for m in inbox if m["direction"] == "in")
        self.client.post(f"/messages/{ack['id']}/read")
        self.assertEqual(self.client.get("/messages/unread-count").json()["unread"], 0)

    def test_an_email_sent_to_the_interviewer_is_kept(self):
        res = self.client.post("/messages/sent", json={
            "recipient_email": "hr@demo.test", "subject": "Confirming my interview",
            "body": "I will attend.", "is_demo": True,
        })
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual((res.json()["kind"], res.json()["sender_email"]), ("sent", "student@example.com"))
