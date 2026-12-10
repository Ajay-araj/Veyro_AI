"""Phase 5 unit and integration tests for Job Discovery and Recommendations."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
import requests
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import Base, get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from tests.support import fake_embeddings, user_sessionmaker  # noqa: E402
from app.models import DiscoveredJob, Resume, UserMemory  # noqa: E402
from app.services.ai_provider import AIResponse, AIService, AllProvidersFailedError  # noqa: E402
from app.services.job_discovery import JobDiscoveryService  # noqa: E402
from app.services.job_sources import (  # noqa: E402
    AdzunaJobSource,
    ArbeitnowJobSource,
    LinkedInJobSource,
    NaukriJobSource,
    UnstopJobSource,
    RemotiveJobSource,
)
from app.services.rag_service import RAGService  # noqa: E402


# Listings older than JOB_MAX_AGE_DAYS are dropped, so fixture dates are
# relative to today rather than fixed.
def _days_ago_iso(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")


def _days_ago_ts(days: int) -> int:
    return int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp())


class FakeGETResponse:
    """Minimal mock HTTP response for requests.Session.get."""

    def __init__(self, status_code: int, payload: dict) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> dict:
        return self._payload


class TestPhase5JobDiscovery(unittest.TestCase):
    """Verify job sources, normalization, deduplication, matching, and agent tool."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.temp_path = Path(self.temp_dir.name)
        db_file = self.temp_path / "test_phase5.db"

        self.engine = create_engine(
            f"sqlite:///{db_file.as_posix()}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(bind=self.engine)
        self.TestingSessionLocal = user_sessionmaker(self.engine)

        db = self.TestingSessionLocal()
        try:
            resume = Resume(
                filename="python_resume.pdf",
                extracted_text=(
                    "PROFESSIONAL SUMMARY\nPython Backend Engineer with FastAPI, PostgreSQL, Docker, and React.\n"
                    "TECHNICAL SKILLS\nPython, FastAPI, PostgreSQL, Docker, React, Git\n"
                    "PROJECTS\nBuilt scalable REST APIs using FastAPI and PostgreSQL."
                ),
            )
            mem = UserMemory(category="location", memory="Prefers remote or Bangalore roles")
            db.add_all([resume, mem])
            db.commit()
            db.refresh(resume)
            self.resume_id = resume.id
        finally:
            db.close()

        self.remotive_session = MagicMock()
        self.remotive_session.get.return_value = FakeGETResponse(
            200,
            {
                "jobs": [
                    {
                        "id": 101,
                        "url": "https://remotive.com/remote-jobs/software-dev/python-fastapi-101",
                        "title": "Python FastAPI Engineer",
                        "company_name": "CloudScale",
                        "candidate_required_location": "Worldwide",
                        "publication_date": _days_ago_iso(6),
                        "tags": ["Python", "FastAPI", "PostgreSQL"],
                        "description": "<p>Build APIs with <b>Python</b>, FastAPI, Docker, and Kubernetes. 2+ years experience.</p>",
                    },
                    {
                        "id": 102,
                        "url": "https://remotive.com/remote-jobs/software-dev/ml-intern-102",
                        "title": "Machine Learning Internship",
                        "company_name": "DataSpark",
                        "candidate_required_location": "Worldwide",
                        "publication_date": _days_ago_iso(5),
                        "tags": ["Python", "Machine Learning"],
                        "description": "<p>Remote ML internship using Python and PyTorch.</p>",
                    },
                ]
            },
        )

        self.arbeitnow_session = MagicMock()
        self.arbeitnow_session.get.return_value = FakeGETResponse(
            200,
            {
                "data": [
                    # Duplicate of CloudScale Python FastAPI Engineer (different URL, same title+company)
                    {
                        "slug": "python-fastapi-cloudscale",
                        "company_name": "CloudScale",
                        "title": "Python FastAPI Engineer",
                        "description": "<p>Python and FastAPI backend role.</p>",
                        "remote": True,
                        "url": "https://www.arbeitnow.com/jobs/python-fastapi-cloudscale",
                        "tags": ["Python", "FastAPI"],
                        "location": "Remote",
                        "created_at": _days_ago_ts(3),
                    },
                    {
                        "slug": "ai-engineer-bangalore",
                        "company_name": "Veyro Partners",
                        "title": "AI Backend Engineer",
                        "description": "<p>Onsite hybrid role in Bangalore working with Python, FastAPI, and RAG.</p>",
                        "remote": False,
                        "url": "https://www.arbeitnow.com/jobs/ai-engineer-bangalore",
                        "tags": ["Python", "RAG"],
                        "location": "Bangalore",
                        "created_at": _days_ago_ts(2),
                    },
                ]
            },
        )

        self.discovery_service = JobDiscoveryService(
            sources=[
                RemotiveJobSource(session=self.remotive_session, cache_ttl=0),
                ArbeitnowJobSource(session=self.arbeitnow_session, cache_ttl=0),
                AdzunaJobSource(app_id="", app_key=""),
                LinkedInJobSource(),
                NaukriJobSource(),
                UnstopJobSource(),
            ]
        )

        self.rag_service = RAGService(
            session_factory=self.TestingSessionLocal,
            embedding_service=fake_embeddings(),
            uploads_dir=self.temp_path / "uploads",
        )
        self.app = create_app(rag_service=self.rag_service)

        def override_get_db():
            session = self.TestingSessionLocal()
            try:
                yield session
            finally:
                session.close()

        self.app.dependency_overrides[get_db] = override_get_db
        self.app.state.job_discovery_service = self.discovery_service
        self.mock_ai_service = MagicMock(spec=AIService)
        self.app.state.ai_service = self.mock_ai_service
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.app.dependency_overrides.clear()
        self.rag_service.close()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def test_get_job_sources_honest_capabilities(self) -> None:
        resp = self.client.get("/jobs/sources")
        self.assertEqual(resp.status_code, 200)
        by_name = {s["source_name"]: s for s in resp.json()}

        self.assertTrue(by_name["remotive"]["permitted_api_available"])
        self.assertTrue(by_name["arbeitnow"]["permitted_api_available"])
        self.assertEqual(by_name["adzuna"]["status"], "unconfigured")
        self.assertFalse(by_name["linkedin"]["permitted_api_available"])
        self.assertEqual(by_name["linkedin"]["status"], "search_link_only")
        self.assertIn("linkedin.com/jobs/search", by_name["linkedin"]["search_url"])
        self.assertFalse(by_name["naukri"]["permitted_api_available"])
        self.assertEqual(by_name["naukri"]["status"], "search_link_only")
        self.assertIn("naukri.com", by_name["naukri"]["search_url"])

    def test_job_search_normalization_dedup_persistence_and_get_by_id(self) -> None:
        resp = self.client.post(
            "/jobs/search",
            json={
                "role": "Python FastAPI Engineer",
                "skills": ["Python", "FastAPI"],
                "work_mode": "remote",
            },
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()

        # CloudScale duplicate from Arbeitnow should be removed
        titles_companies = [(j["title"], j["company"]) for j in data["jobs"]]
        self.assertEqual(titles_companies.count(("Python FastAPI Engineer", "CloudScale")), 1)
        self.assertTrue(all(j["work_mode"] == "remote" for j in data["jobs"]))

        first_job = data["jobs"][0]
        self.assertIsNotNone(first_job["id"])
        self.assertIn("https://", first_job["source_url"])
        self.assertIn("Python", first_job["required_skills"])
        self.assertNotIn("<p>", first_job["description"])
        self.assertTrue(first_job["retrieved_at"])

        # LinkedIn and Naukri search links included honestly
        link_sources = {s["source_name"] for s in data["search_links"]}
        self.assertEqual(link_sources, {"linkedin", "naukri", "unstop"})

        # GET /jobs/{job_id} retrieves persisted job
        get_resp = self.client.get(f"/jobs/{first_job['id']}")
        self.assertEqual(get_resp.status_code, 200)
        self.assertEqual(get_resp.json()["source_url"], first_job["source_url"])

        # Re-searching should update in place rather than creating duplicate DB rows
        resp2 = self.client.post(
            "/jobs/search",
            json={"role": "Python FastAPI Engineer", "work_mode": "remote"},
        )
        self.assertEqual(resp2.status_code, 200)
        db = self.TestingSessionLocal()
        try:
            count = db.query(DiscoveredJob).filter(
                DiscoveredJob.source_url == first_job["source_url"]
            ).count()
            self.assertEqual(count, 1)
        finally:
            db.close()

    def test_unavailable_source_and_invalid_params_handled_gracefully(self) -> None:
        # Simulate Remotive timing out while Arbeitnow still works
        self.remotive_session.get.side_effect = requests.exceptions.Timeout("timeout")

        resp = self.client.post(
            "/jobs/search",
            json={"role": "AI Backend Engineer", "location": "Bangalore"},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        statuses = {s["source_name"]: s for s in data["source_statuses"]}
        self.assertEqual(statuses["remotive"]["status"], "unavailable")
        self.assertEqual(statuses["arbeitnow"]["status"], "ok")
        self.assertEqual(len(data["jobs"]), 1)
        self.assertEqual(data["jobs"][0]["location"], "Bangalore")

        # Empty search with no resume in an isolated fresh DB -> 400
        db = self.TestingSessionLocal()
        try:
            db.query(Resume).delete()
            db.query(UserMemory).delete()
            db.commit()
        finally:
            db.close()

        bad_resp = self.client.post("/jobs/search", json={})
        self.assertEqual(bad_resp.status_code, 400)

        missing_job = self.client.get("/jobs/99999")
        self.assertEqual(missing_job.status_code, 404)

    def test_recommendations_match_rank_and_provider_fallback(self) -> None:
        # AI matches two remote jobs with distinct scores; verify ranking order
        self.mock_ai_service.generate.side_effect = [
            AIResponse(
                text=json.dumps(
                    {
                        "job_title": "Python FastAPI Engineer",
                        "required_skills_matched": ["Python", "FastAPI", "PostgreSQL", "Docker"],
                        "required_skills_partial": [],
                        "required_skills_missing": ["Kubernetes"],
                        "preferred_skills_matched": [],
                        "preferred_skills_partial": [],
                        "preferred_skills_missing": [],
                        "relevant_experience_evidence": ["Built REST APIs with FastAPI and PostgreSQL"],
                        "relevant_project_evidence": ["FastAPI project"],
                        "experience_alignment": "strong",
                        "explanation": "Strong FastAPI and PostgreSQL match.",
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            AIResponse(
                text=json.dumps(
                    {
                        "job_title": "Machine Learning Internship",
                        "required_skills_matched": ["Python"],
                        "required_skills_partial": [],
                        "required_skills_missing": ["Machine Learning", "PyTorch"],
                        "preferred_skills_matched": [],
                        "preferred_skills_partial": [],
                        "preferred_skills_missing": [],
                        "relevant_experience_evidence": [],
                        "relevant_project_evidence": [],
                        "experience_alignment": "limited",
                        "explanation": "Matches Python but missing ML and PyTorch.",
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
        ]

        resp = self.client.post(
            "/jobs/recommendations",
            json={
                "resume_id": self.resume_id,
                "role": "Python",
                "work_mode": "remote",
                "limit": 5,
                # Rank both jobs; strict mode would hide the ML internship.
                "strict_match": False,
            },
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        recs = data["recommendations"]
        self.assertEqual(len(recs), 2)
        self.assertGreater(recs[0]["match_score"], recs[1]["match_score"])
        self.assertEqual(recs[0]["job"]["title"], "Python FastAPI Engineer")
        self.assertEqual(recs[0]["scoring_method"], "ai_phase3_job_matcher")
        self.assertIn("Kubernetes", recs[0]["missing_skills"])

        # When AI providers fail, recommendations gracefully use deterministic skill overlap
        self.mock_ai_service.generate.side_effect = AllProvidersFailedError("Both failed")
        fallback_resp = self.client.post(
            "/jobs/recommendations",
            json={"resume_id": self.resume_id, "role": "Python", "work_mode": "remote"},
        )
        self.assertEqual(fallback_resp.status_code, 200)
        fb_recs = fallback_resp.json()["recommendations"]
        self.assertGreater(len(fb_recs), 0)
        self.assertEqual(fb_recs[0]["scoring_method"], "deterministic_skill_overlap")

        # Strict matching (the default) hides the ML internship: the resume
        # lacks two of its core skills (Machine Learning, PyTorch).
        titles = [r["job"]["title"] for r in fb_recs]
        self.assertIn("Python FastAPI Engineer", titles)
        self.assertNotIn("Machine Learning Internship", titles)
        self.assertEqual(fallback_resp.json()["hidden_counts"].get("missing_core"), 1)

    def test_career_agent_discover_jobs_tool_integration(self) -> None:
        self.mock_ai_service.generate.side_effect = [
            # Step 1: Agent chooses discover_jobs
            AIResponse(
                text=json.dumps(
                    {
                        "action": "call_tool",
                        "thought": "User wants remote Python jobs matching their resume.",
                        "tool_name": "discover_jobs",
                        "arguments": {
                            "role": "Python",
                            "work_mode": "remote",
                            "resume_id": self.resume_id,
                            "match_with_resume": False,
                            "limit": 3,
                        },
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            # Step 2: Agent delivers grounded final answer with source URLs
            AIResponse(
                text=json.dumps(
                    {
                        "action": "final_answer",
                        "thought": "Present ranked remote Python jobs and search links.",
                        "answer": (
                            "Top remote match: Python FastAPI Engineer at CloudScale "
                            "(https://remotive.com/remote-jobs/software-dev/python-fastapi-101). "
                            "LinkedIn and Naukri search links are also provided."
                        ),
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
        ]

        resp = self.client.post(
            "/agent/chat",
            json={
                "message": "Show remote Python jobs matching my resume",
                "resume_id": self.resume_id,
            },
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["tools_used"], ["discover_jobs"])
        # The reply is plain text; the job links are on the cards (job_results).
        self.assertNotIn("http", data["answer"])
        self.assertIn("CloudScale", data["answer"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
