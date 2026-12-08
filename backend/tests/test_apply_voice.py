"""Tests for core-skill filtering, the apply assistant, and Sarvam voice/language."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest
import unittest.mock
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.ai_provider import AIResponse  # noqa: E402
from app.services.core_skills import (  # noqa: E402
    candidate_domain,
    core_skills_for_job,
    domain_of_title,
    domains_compatible,
)
from app.services.job_recommender import _deterministic_skill_match, hide_reason  # noqa: E402
from app.services.job_schemas import NormalizedJobListing  # noqa: E402
from app.services import sarvam  # noqa: E402
import tests.test_phase5 as phase5  # noqa: E402  (module import, so its tests aren't collected here)


def _job(title: str, description: str, skills):
    return NormalizedJobListing(
        title=title,
        description=description,
        required_skills=list(skills),
        source_name="test",
        source_url=f"https://example.com/{title.replace(' ', '-')}",
        retrieved_at="2026-12-08T00:00:00+00:00",
    )


class TestCoreSkills(unittest.TestCase):
    def test_topic_tags_are_not_core_skills(self) -> None:
        core = core_skills_for_job(
            "Full-Stack Developer",
            "React and TypeScript front end, AWS backend.",
            ["AWS", "javascript", "react", "Typescript", "healthcare", "admin", "documentation", "mental health"],
        )
        self.assertEqual(set(core), {"AWS", "JavaScript", "React", "TypeScript"})

    def test_title_skills_rank_first_and_list_is_capped(self) -> None:
        core = core_skills_for_job(
            "Python Developer",
            "SQL, SQL, Docker, Git, AWS, React, Linux, Redis",
            ["SQL", "Docker", "Git", "AWS", "React", "Linux", "Redis", "Python"],
        )
        self.assertEqual(core[0], "Python")
        self.assertLessEqual(len(core), 6)

    def test_ambiguous_words_need_clear_use(self) -> None:
        self.assertEqual(
            core_skills_for_job("Writer", "Take the rest of the day; ready to go.", ["REST", "Go"]), []
        )
        self.assertEqual(
            core_skills_for_job("Backend Engineer", "We use Go, Python and REST APIs.", ["REST", "Go", "Python"]),
            ["REST", "Go", "Python"],
        )

    def test_domains(self) -> None:
        self.assertEqual(domain_of_title("Remote Office Assistant"), "admin")
        self.assertEqual(domain_of_title("Linux Software Engineer"), "software")
        self.assertEqual(domain_of_title("Senior Mechanical Engineer"), "hardware")
        self.assertEqual(candidate_domain(None, ["Python", "React", "SQL"]), "software")
        self.assertTrue(domains_compatible("software", "data"))
        self.assertFalse(domains_compatible("software", "admin"))
        self.assertTrue(domains_compatible(None, "admin"))

    def test_hide_rules(self) -> None:
        skills = ["Python", "FastAPI", "SQL", "Docker"]
        role = "Backend Developer"
        domain = candidate_domain(role, skills)

        one_missing = _deterministic_skill_match(
            _job("Backend Developer", "Python, FastAPI, Docker and Kubernetes.", ["Python", "FastAPI", "Docker", "Kubernetes"]),
            skills, role,
        )
        self.assertIsNone(hide_reason(one_missing, domain, True, role))
        self.assertEqual(one_missing.missing_skills, ["Kubernetes"])

        two_missing = _deterministic_skill_match(
            _job("Backend Developer", "Java, Spring Boot and Kubernetes, some Python.", ["Java", "Kubernetes", "Python"]),
            skills, role,
        )
        self.assertEqual(hide_reason(two_missing, domain, True, role), "missing_core")

        office = _deterministic_skill_match(
            _job("Remote Office Assistant", "Excel and email.", ["Excel"]), skills, role,
        )
        self.assertEqual(hide_reason(office, domain, True, role), "off_domain")


class TestApplyAssistantAndVoice(unittest.TestCase):
    """Uses the phase 5 app fixture: fake job sources, a stored resume, mock AI."""

    setUp = phase5.TestPhase5JobDiscovery.setUp
    tearDown = phase5.TestPhase5JobDiscovery.tearDown

    def _first_job_id(self) -> int:
        resp = self.client.post("/jobs/search", json={"role": "Python", "limit": 5})
        self.assertEqual(resp.status_code, 200)
        return resp.json()["jobs"][0]["id"]

    def test_draft_record_list_and_update_application(self) -> None:
        job_id = self._first_job_id()
        self.mock_ai_service.generate.return_value = AIResponse(
            text=json.dumps(
                {
                    "cover_letter": "Dear hiring team,\nI build FastAPI services.",
                    "short_pitch": "I ship Python APIs.",
                    "key_points": ["FastAPI project"],
                }
            ),
            provider="groq",
            model="test",
        )
        draft = self.client.post("/applications/draft", json={"job_id": job_id})
        self.assertEqual(draft.status_code, 200, draft.text)
        self.assertIn("FastAPI", draft.json()["cover_letter"])
        self.assertEqual(draft.json()["resume_id"], self.resume_id)

        created = self.client.post(
            "/applications",
            json={"job_id": job_id, "status": "applied", "cover_letter": draft.json()["cover_letter"]},
        )
        self.assertEqual(created.status_code, 200, created.text)
        # Applying again to the same listing updates the one record.
        again = self.client.post("/applications", json={"job_id": job_id, "status": "saved"})
        self.assertEqual(again.json()["id"], created.json()["id"])

        listed = self.client.get("/applications").json()
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["status"], "saved")
        self.assertIn("FastAPI", listed[0]["cover_letter"])

        updated = self.client.patch(f"/applications/{listed[0]['id']}", json={"status": "interview"})
        self.assertEqual(updated.json()["status"], "interview")
        self.assertEqual(self.client.patch("/applications/999", json={"status": "offer"}).status_code, 404)
        self.assertEqual(self.client.post("/applications", json={"job_id": 999}).status_code, 404)

    def test_voice_without_key_is_a_clear_503(self) -> None:
        with patch.object(sarvam, "_api_key", return_value=""):
            langs = self.client.get("/voice/languages").json()
            self.assertFalse(langs["configured"])
            self.assertIn("hi-IN", {l["code"] for l in langs["languages"]})
            resp = self.client.post(
                "/voice/transcribe", files={"file": ("a.webm", b"abc", "audio/webm")}
            )
        self.assertEqual(resp.status_code, 503)
        self.assertIn("SARVAM_API_KEY", resp.json()["detail"])

    def test_agent_translates_message_and_answer(self) -> None:
        self.mock_ai_service.generate.return_value = AIResponse(
            text=json.dumps({"action": "final_answer", "answer": "Hello! How can I help?"}),
            provider="groq",
            model="test",
        )
        calls = []

        def fake_translate(text, source, target):
            calls.append((source, target))
            return f"[{target}] {text}"

        with patch.object(sarvam, "translate", side_effect=fake_translate):
            resp = self.client.post("/agent/chat", json={"message": "नमस्ते", "language": "hi-IN"})
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(calls[0], ("hi-IN", "en-IN"))
        self.assertEqual(calls[-1], ("en-IN", "hi-IN"))
        self.assertEqual(data["language"], "hi-IN")
        self.assertEqual(data["message_english"], "[en-IN] नमस्ते")
        self.assertTrue(data["answer"].startswith("[hi-IN] "))
        self.assertFalse(data["answer_english"].startswith("[hi-IN]"))

    def test_translation_failure_keeps_english_answer(self) -> None:
        self.mock_ai_service.generate.return_value = AIResponse(
            text=json.dumps({"action": "final_answer", "answer": "Hello!"}),
            provider="groq",
            model="test",
        )

        def flaky(text, source, target):
            if target == "en-IN":
                return "hello"
            raise sarvam.SarvamError("Sarvam translation failed (500)")

        with patch.object(sarvam, "translate", side_effect=flaky):
            resp = self.client.post("/agent/chat", json={"message": "नमस्ते", "language": "hi-IN"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Sarvam", resp.json()["translation_error"])
        self.assertEqual(resp.json()["answer"], resp.json()["answer_english"])


class TestSarvamChunking(unittest.TestCase):
    def test_long_text_is_split_under_the_limit(self) -> None:
        text = ("This is a sentence. " * 200) + "\n" + ("Short line.\n" * 50)
        pieces = sarvam._chunks(text)
        self.assertTrue(all(len(p) <= 1800 for p in pieces))
        self.assertEqual("".join(pieces).replace("\n", "").replace(" ", ""),
                         text.replace("\n", "").replace(" ", ""))

    def test_browser_codec_suffix_is_dropped_from_the_upload_type(self) -> None:
        # Sarvam rejects "audio/webm;codecs=opus" (400) but accepts "audio/webm".
        response = unittest.mock.MagicMock(status_code=200)
        response.json.return_value = {"transcript": "hello", "language_code": "en-IN"}
        with patch.object(sarvam, "_api_key", return_value="k"), \
                patch.object(sarvam.requests, "post", return_value=response) as post:
            sarvam.transcribe(b"audio-bytes", "speech.webm", "audio/webm;codecs=opus")
        _name, _data, sent_type = post.call_args.kwargs["files"]["file"]
        self.assertEqual(sent_type, "audio/webm")


if __name__ == "__main__":
    unittest.main()
