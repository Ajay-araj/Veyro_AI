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

        emails = []

        def fake_send(to, subject, body, **kwargs):
            emails.append({"to": to, "subject": subject, "body": body, "reply_to": kwargs.get("reply_to")})
            return True

        with patch.object(self.messages.mailer, "support_email", return_value="help@veyro.test"), \
                patch.object(self.messages.mailer, "is_configured", return_value=True), \
                patch.object(self.messages.mailer, "send_email", side_effect=fake_send):
            res = self.client.post("/support", json={
                "category": "technical", "subject": "Mic not working",
                "message": "The microphone button does nothing on my laptop.",
            })
        self.assertEqual(res.status_code, 200, res.text)
        request, ack = emails  # first to support, then the acknowledgement to the user
        self.assertEqual(request["to"], "help@veyro.test")
        self.assertEqual(request["reply_to"], "student@example.com")  # the team replies to the user
        self.assertIn("Technical problem", request["subject"])
        self.assertEqual(ack["to"], "student@example.com")
        self.assertIn("resolve your problem soon", ack["body"])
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


class TestDemoJobsInSearch(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(bind=self.engine)
        self.db = bind_user(Session(self.engine), 1)

    def tearDown(self) -> None:
        self.db.close()

    def test_picks_the_closest_demo_jobs(self):
        rows = demo_data.demo_jobs_for_search(self.db, "customer support Tamil Malayalam")
        self.assertEqual(len(rows), 3)
        self.assertIn("Customer Support", rows[0].title)
        self.assertTrue(all(r.source == "demo" for r in rows))

    def test_follows_jobs_versus_internships(self):
        jobs = demo_data.demo_jobs_for_search(self.db, "python developer", job_type="job", limit=5)
        interns = demo_data.demo_jobs_for_search(self.db, "python developer", job_type="internship", limit=5)
        self.assertTrue(jobs and all("Intern" not in r.title for r in jobs))
        self.assertEqual([r.title for r in interns], ["Python Developer Intern"])

    def test_results_keep_demo_jobs_separate_from_real_ones(self):
        from app.services.agent_tools import format_job_results

        text = format_job_results({"recommendations": [], "demo_jobs": [{"title": "x"}]})
        self.assertIn("DEMO job", text)
        self.assertIn("not real", text)


class TestApplicationLetter(unittest.TestCase):
    def test_falls_back_to_a_plain_letter_when_no_ai_answers(self):
        from app.services.applications import write_application_letter
        from app.services.job_schemas import NormalizedJobListing

        job = NormalizedJobListing(
            title="Support Executive", company="BrightPath", description="Support role",
            source_name="demo", source_url="https://demo.veyro.app/jobs/x", retrieved_at="2026-12-09",
        )

        class Broken:
            def generate(self, *a, **k):
                raise RuntimeError("all providers down")

        result = write_application_letter(Broken(), "ANANYA IYER\nananya@example.com\nPython, SQL", job)
        self.assertEqual(result.subject, "Application for Support Executive at BrightPath")
        self.assertIn("Dear BrightPath hiring team,", result.letter)
        self.assertIn("My resume is attached.", result.letter)
        self.assertTrue(result.letter.endswith("Ananya Iyer"))
        self.assertIsNone(result.provider)


class TestTruncateConversation(unittest.TestCase):
    def test_editing_a_prompt_drops_the_later_turns(self):
        from app.services.workspace import add_message, conversation_detail, get_or_create_conversation, truncate_conversation

        engine = create_engine("sqlite://")
        Base.metadata.create_all(bind=engine)
        db = bind_user(Session(engine), 1)
        conv = get_or_create_conversation(db, None, "first")
        for role, text in [("user", "q1"), ("assistant", "a1"), ("user", "q2"), ("assistant", "a2")]:
            add_message(db, conv, role, text)
        self.assertEqual(truncate_conversation(db, conv.id, 2), 2)
        self.assertEqual([m.content for m in conversation_detail(db, conv.id).messages], ["q1", "a1"])
        db.close()


class TestPlainReply(unittest.TestCase):
    def test_links_bold_and_headings_are_removed(self):
        from app.services.plain_reply import plain_reply

        raw = (
            "## Results\n**I scanned 74 listings.** The best is [BrightPath](https://x.example/job/1) "
            "(https://linkedin.com/jobs/view/42).\n\n---\n- Apply at https://naukri.com/abc\n- Nimbus Labs fits too."
        )
        out = plain_reply(raw)
        self.assertNotIn("http", out)
        self.assertNotIn("**", out)
        self.assertNotIn("##", out)
        self.assertNotIn("---", out)
        self.assertIn("I scanned 74 listings. The best is BrightPath.", out)
        self.assertIn("- Nimbus Labs fits too.", out)


class TestShortSummaryAndMoreJobs(unittest.TestCase):
    def test_summary_is_short_and_names_the_best_job(self):
        from app.services.agent_tools import summarize_job_results

        data = {
            "scanned_count": 74, "min_fit_score": 4,
            "recommendations": [{"job": {"title": "BPO Executive", "company": "Victory Corp"},
                                 "fit_summary": "Good entry-level role welcoming freshers."}],
            "more_jobs": [{"job": {"title": "Support Associate"}}],
        }
        text = summarize_job_results(data)
        self.assertIn("I scanned 74 listings and picked 2 for you.", text)
        self.assertIn("The best match is BPO Executive at Victory Corp: good entry-level role", text)
        self.assertNotIn("[Job]", text)
        self.assertIn("1 listing ", summarize_job_results({"scanned_count": 1, "more_jobs": [{"job": {"title": "X"}}]}))

    def test_jobs_shown_earlier_in_the_chat_are_remembered(self):
        from app.services.workspace import add_message, get_or_create_conversation, shown_job_urls

        engine = create_engine("sqlite://")
        Base.metadata.create_all(bind=engine)
        db = bind_user(Session(engine), 1)
        conv = get_or_create_conversation(db, None, "bpo jobs")
        add_message(db, conv, "user", "bpo jobs")
        add_message(db, conv, "assistant", "found", payload={"job_results": {
            "recommendations": [{"job": {"source_url": "https://a.example/1"}}],
            "more_jobs": [{"job": {"source_url": "https://a.example/2"}}],
            "demo_jobs": [{"source_url": "https://demo.veyro.app/jobs/x"}],
        }})
        self.assertEqual(shown_job_urls(db, conv), ["https://a.example/1", "https://a.example/2"])
        db.close()


class TestSendApplicationEmail(unittest.TestCase):
    def test_sent_from_veyro_with_resume_attached_reply_to_and_cc_the_user(self):
        import tempfile
        from datetime import datetime as _dt
        from pathlib import Path as _P
        from unittest.mock import patch

        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from sqlalchemy.pool import StaticPool

        from app.database import get_current_user_id, get_db
        from app.models import Resume, User
        from app.routers import applications

        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(bind=engine)
        uploads = _P(tempfile.mkdtemp())
        (uploads / "stored_ab12.pdf").write_bytes(b"%PDF-1.4 resume")
        with Session(engine) as db:
            db.add(User(id=1, email="student@example.com", name="Ananya Iyer", created_at=_dt.now(timezone.utc)))
            db.add(Resume(id=1, user_id=1, filename="Ananya_Resume.pdf", stored_filename="stored_ab12.pdf", extracted_text="x"))
            db.commit()
            job_id = demo_data.ensure_demo_jobs(bind_user(db, 1))[0].id

        def override_db():
            db = bind_user(Session(engine), 1)
            try:
                yield db
            finally:
                db.close()

        app = FastAPI()
        app.include_router(applications.router)
        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user_id] = lambda: 1
        calls = []

        def fake_send(to, subject, body, **kwargs):
            calls.append({"to": to, **kwargs})
            return True

        with patch.object(applications, "UPLOADS_DIR", uploads), \
                patch.object(applications.mailer, "is_configured", return_value=True), \
                patch.object(applications.mailer, "send_email", side_effect=fake_send), \
                TestClient(app) as client:
            res = client.post("/applications/send-email", json={
                "job_id": job_id, "resume_id": 1, "to": "careers@demo.test",
                "subject": "Application for Support", "body": "Dear team, ...",
            })
            apps = client.get("/applications").json()

        self.assertEqual(res.status_code, 200, res.text)
        self.assertTrue(res.json()["attached"])
        self.assertIn("student%40example.com", res.json()["gmail_url"])
        sent = calls[0]
        self.assertEqual(sent["to"], "careers@demo.test")
        self.assertEqual((sent["reply_to"], sent["cc"]), ("student@example.com", "student@example.com"))
        self.assertEqual(sent["attachment_name"], "Ananya_Resume.pdf")
        self.assertEqual(sent["from_name"], "Ananya Iyer via Veyro")
        self.assertEqual(apps[0]["applied_via"], "email")
        self.assertTrue(apps[0]["is_demo"] and apps[0]["reply_due_at"])  # demo company replies later


class TestResumePdfInDatabase(unittest.TestCase):
    def test_pdf_comes_from_the_database_when_the_disk_copy_is_gone(self):
        import tempfile
        from pathlib import Path as _P

        from app.models import Resume
        from app.routers.resume import resume_pdf_bytes

        empty_uploads = _P(tempfile.mkdtemp())  # like a fresh server: nothing on disk
        stored = Resume(filename="cv.pdf", stored_filename="gone.pdf", extracted_text="x", file_data=b"%PDF-1.4 db")
        self.assertEqual(resume_pdf_bytes(stored, empty_uploads), b"%PDF-1.4 db")
        # Older rows without file_data still work while the disk file exists.
        (empty_uploads / "old.pdf").write_bytes(b"%PDF-1.4 disk")
        old = Resume(filename="old.pdf", stored_filename="old.pdf", extracted_text="x")
        self.assertEqual(resume_pdf_bytes(old, empty_uploads), b"%PDF-1.4 disk")
        self.assertIsNone(resume_pdf_bytes(Resume(filename="x.pdf", extracted_text="x"), empty_uploads))
