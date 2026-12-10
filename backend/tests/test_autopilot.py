"""Tests for direct job feeds, 5-point fit scoring, chat history, profile and language detect."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import env as env_module  # noqa: E402
from app.services import sarvam  # noqa: E402
from app.services.ai_provider import AIResponse, AIService  # noqa: E402
from app.services.fit_scorer import deterministic_fit, score_fit  # noqa: E402
from app.services.job_recommender import _deterministic_skill_match  # noqa: E402
from app.services.job_schemas import NormalizedJobListing  # noqa: E402
from app.services.job_sources import (  # noqa: E402
    JobSearchCriteria,
    JoobleJobSource,
    JSearchJobSource,
    default_job_sources,
)
import tests.test_phase5 as phase5  # noqa: E402  (module import: its tests aren't collected here)


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def _listing(title, description="Python developer role", skills=("Python",)):
    return NormalizedJobListing(
        title=title,
        description=description,
        required_skills=list(skills),
        source_name="test",
        source_url=f"https://example.com/{title.replace(' ', '-')}",
        retrieved_at="2026-12-08T00:00:00+00:00",
    )


class TestJobFeeds(unittest.TestCase):
    def test_no_link_only_sources_by_default(self) -> None:
        names = [s.name for s in default_job_sources()]
        self.assertEqual(names, ["jsearch", "jobspipe", "careerjet", "jooble", "adzuna", "remotive"])

    def test_jsearch_parses_jobs_and_monthly_salary(self) -> None:
        session = MagicMock()
        session.get.return_value = FakeResponse(
            200,
            {
                "status": "OK",
                "data": [
                    {
                        "job_id": "a1",
                        "job_title": "Python Developer",
                        "employer_name": "Acme",
                        "job_publisher": "LinkedIn",
                        "job_apply_link": "https://www.linkedin.com/jobs/view/1",
                        "job_description": "Build APIs with Python and FastAPI.",
                        "job_city": "Bengaluru",
                        "job_state": "Karnataka",
                        "job_country": "IN",
                        "job_is_remote": False,
                        "job_posted_at_datetime_utc": "2026-12-01T00:00:00.000Z",
                        "job_min_salary": 30000,
                        "job_max_salary": 50000,
                        "job_salary_period": "MONTH",
                        "job_highlights": {"Qualifications": ["2+ years of Python"]},
                    },
                    {"job_title": "No link"},
                ],
            },
        )
        source = JSearchJobSource(api_key="k", session=session)
        jobs, status = source.search(JobSearchCriteria(role="Python developer", location="Bangalore"))
        self.assertEqual(status.status, "ok")
        self.assertEqual(len(jobs), 1)
        job = jobs[0]
        self.assertEqual(job.source_name, "jsearch:LinkedIn")
        self.assertEqual((job.salary_min, job.salary_max, job.salary_currency), (360000, 600000, "INR"))
        self.assertIn("India", job.location)
        self.assertIn("FastAPI", job.required_skills)
        params = session.get.call_args.kwargs["params"]
        self.assertEqual(params["query"], "Python developer in Bangalore")
        self.assertEqual(session.get.call_args.kwargs["headers"]["x-rapidapi-key"], "k")

    def test_jsearch_v2_shape_and_bad_key(self) -> None:
        session = MagicMock()
        session.get.return_value = FakeResponse(
            200,
            {"data": {"jobs": [{"job_title": "Dev", "job_apply_link": "https://x/1", "job_publisher": "Naukri.com"}]}},
        )
        jobs, _ = JSearchJobSource(api_key="k", session=session).search(JobSearchCriteria(role="Dev"))
        self.assertEqual(jobs[0].source_name, "jsearch:Naukri.com")
        session.get.return_value = FakeResponse(403, {})
        jobs, status = JSearchJobSource(api_key="k", session=session).search(JobSearchCriteria(role="Dev"))
        self.assertEqual((jobs, status.status), ([], "unavailable"))
        self.assertIn("JSEARCH_API_KEY", status.message)

    def test_jooble_parses_jobs(self) -> None:
        session = MagicMock()
        session.post.return_value = FakeResponse(
            200,
            {
                "totalCount": 1,
                "jobs": [
                    {
                        "title": "Junior Python Developer",
                        "location": "Pune, Maharashtra",
                        "snippet": "Python, Django and REST APIs.",
                        "salary": "₹25k - ₹40k per month",
                        "source": "naukri.com",
                        "link": "https://jooble.org/desc/1",
                        "company": "Beta",
                        "updated": "2026-12-05T00:00:00",
                        "id": 1,
                    }
                ],
            },
        )
        jobs, status = JoobleJobSource(api_key="k", session=session).search(
            JobSearchCriteria(role="Python developer", min_salary=240000)
        )
        self.assertEqual(status.status, "ok")
        self.assertEqual((jobs[0].salary_min, jobs[0].salary_max), (300000, 480000))
        body = session.post.call_args.kwargs["json"]
        self.assertEqual((body["keywords"], body["location"], body["salary"]), ("Python developer", "India", 240000))

    def test_keys_are_read_from_env_file_without_restart(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text("JOOBLE_API_KEY=\n", encoding="utf-8")
            clean_env = {k: v for k, v in os.environ.items() if k != "JOOBLE_API_KEY"}
            with patch.object(env_module, "_ENV_PATH", env_path), patch.object(env_module, "_cache", (-1.0, {})),                     patch.dict(os.environ, clean_env, clear=True):
                source = JoobleJobSource()
                self.assertFalse(source.is_configured())
                env_path.write_text("JOOBLE_API_KEY=abc\n", encoding="utf-8")
                os.utime(env_path, (1, 2))  # make sure the mtime changes
                self.assertTrue(source.is_configured())


class TestFitScoring(unittest.TestCase):
    def _items(self):
        return [
            _deterministic_skill_match(_listing(f"Python Developer {i}"), ["Python"], "Python Developer")
            for i in range(10)
        ]

    def test_scores_in_batches_and_sets_reasons(self) -> None:
        ai = MagicMock(spec=AIService)

        def fake_generate(prompt, system_instruction=None):
            n = sum(1 for line in prompt.splitlines() if "] Python Developer" in line)
            scores = [
                {"i": i, "score": 4.5 if i % 2 == 0 else 2.5, "role": "fits", "skills": "has Python",
                 "experience": "ok", "salary": "not stated", "summary": f"job {i}"}
                for i in range(n)
            ]
            return AIResponse(text=json.dumps({"scores": scores}), provider="groq", model="t")

        ai.generate.side_effect = fake_generate
        items = self._items()
        self.assertTrue(score_fit(ai, "Python developer resume", "Target role: Python Developer", items))
        self.assertEqual(ai.generate.call_count, 1)  # 10 jobs fit in one batch (up to 15)
        self.assertEqual(items[0].fit_score, 4.5)
        self.assertEqual(items[1].fit_score, 2.5)
        self.assertEqual(items[0].fit_reasons["skills"], "has Python")
        self.assertEqual(items[0].scoring_method, "ai_fit_score")

    def test_failure_falls_back_to_skill_score(self) -> None:
        ai = MagicMock(spec=AIService)
        ai.generate.side_effect = RuntimeError("down")
        items = self._items()
        self.assertFalse(score_fit(ai, "resume", "", items))
        self.assertEqual(items[0].fit_score, deterministic_fit(items[0].match_score))


class TestWorkspaceAndAgent(unittest.TestCase):
    """Uses the phase 5 app fixture: fake job sources, a stored resume, mock AI."""

    setUp = phase5.TestPhase5JobDiscovery.setUp
    tearDown = phase5.TestPhase5JobDiscovery.tearDown

    def _final(self, text):
        return AIResponse(text=json.dumps({"action": "final_answer", "answer": text}), provider="groq", model="t")

    def test_profile_round_trip(self) -> None:
        self.assertIsNone(self.client.get("/profile").json()["name"])
        saved = self.client.put(
            "/profile",
            json={"name": "Asha", "target_role": "Python developer", "expected_monthly_salary": 40000},
        ).json()
        self.assertEqual(saved["name"], "Asha")
        self.assertEqual(self.client.get("/profile").json()["expected_monthly_salary"], 40000)

    def test_chat_is_saved_and_history_reused(self) -> None:
        self.mock_ai_service.generate.return_value = self._final("Hello! How can I help?")
        first = self.client.post("/agent/chat", json={"message": "hi there"}).json()
        conv_id = first["conversation_id"]
        self.assertIsNotNone(conv_id)

        self.mock_ai_service.generate.return_value = self._final("Sure.")
        second = self.client.post("/agent/chat", json={"message": "and again", "conversation_id": conv_id}).json()
        self.assertEqual(second["conversation_id"], conv_id)
        # The stored earlier turns went into the planner prompt as history.
        prompt = self.mock_ai_service.generate.call_args.args[0]
        self.assertIn("hi there", prompt)

        listed = self.client.get("/conversations").json()
        self.assertEqual([c["id"] for c in listed], [conv_id])
        self.assertEqual(listed[0]["title"], "hi there")
        detail = self.client.get(f"/conversations/{conv_id}").json()
        self.assertEqual([m["role"] for m in detail["messages"]], ["user", "assistant", "user", "assistant"])

        self.assertEqual(self.client.patch(f"/conversations/{conv_id}", json={"title": "Greetings"}).json()["title"], "Greetings")
        self.assertEqual(self.client.delete(f"/conversations/{conv_id}").status_code, 204)
        self.assertEqual(self.client.get(f"/conversations/{conv_id}").status_code, 404)

    def test_typed_indian_language_is_detected(self) -> None:
        self.mock_ai_service.generate.return_value = self._final("Here you go.")
        with patch.object(sarvam, "is_configured", return_value=True), \
             patch.object(sarvam, "detect_language", return_value="ta-IN") as detect, \
             patch.object(sarvam, "translate", side_effect=lambda t, s, d: f"[{d}] {t}"):
            data = self.client.post("/agent/chat", json={"message": "எனக்கு வேலை வேண்டும்"}).json()
        detect.assert_called_once()
        self.assertEqual(data["language"], "ta-IN")
        self.assertTrue(data["answer"].startswith("[ta-IN]"))

    def test_english_text_skips_detection(self) -> None:
        self.mock_ai_service.generate.return_value = self._final("Hi.")
        with patch.object(sarvam, "detect_language") as detect:
            self.client.post("/agent/chat", json={"message": "find me jobs"})
        detect.assert_not_called()

    def test_settings_status_lists_feeds_and_voice(self) -> None:
        self.mock_ai_service.get_status.return_value = {"providers": {}}
        data = self.client.get("/settings/status").json()
        self.assertIn("job_feeds", data)
        self.assertIn("configured", data["voice"])


if __name__ == "__main__":
    unittest.main()
