"""Phase 3 unit and API integration tests for the six Career AI tools."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import Base, get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from tests.support import fake_embeddings, user_sessionmaker  # noqa: E402
from app.models import JobDescription, LearningResource, Resume, UserMemory  # noqa: E402
from app.services.ai_provider import (  # noqa: E402
    AIResponse,
    AIService,
    AllProvidersFailedError,
    GeminiProvider,
    GroqProvider,
)
from app.services.rag_service import RAGService  # noqa: E402


class TestPhase3CareerTools(unittest.TestCase):
    """Verify all six Phase 3 tools, scoring, RAG context, errors, and failover."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.temp_path = Path(self.temp_dir.name)
        db_file = self.temp_path / "test_phase3.db"

        self.engine = create_engine(
            f"sqlite:///{db_file.as_posix()}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(bind=self.engine)
        self.TestingSessionLocal = user_sessionmaker(self.engine)

        db = self.TestingSessionLocal()
        try:
            resume = Resume(
                filename="candidate_resume.pdf",
                extracted_text=(
                    "PROFESSIONAL SUMMARY\nSoftware Engineer building REST APIs with Python, FastAPI, React, and PostgreSQL.\n"
                    "TECHNICAL SKILLS\nPython, FastAPI, JavaScript, TypeScript, React, PostgreSQL, Docker\n"
                    "PROJECTS\nCareer Navigator App using FastAPI and React.\n"
                    "EDUCATION\nB.E. in Computer Science"
                ),
            )
            jd = JobDescription(
                title="AI Backend Engineer",
                company="Veyro Tech",
                description=(
                    "Location: Bengaluru (Hybrid). Requires 2+ years experience in Python, FastAPI, "
                    "PostgreSQL, ChromaDB, and Docker. Preferred: Kubernetes, PyTorch."
                ),
                created_at=datetime(2026, 12, 7, tzinfo=timezone.utc),
            )
            resource = LearningResource(
                title="Vector Databases Study Guide",
                filename="vector_db_guide.md",
                source_info="Curated guide",
                content="Learn ChromaDB embeddings, HNSW indexing, Docker containers, and Kubernetes deployment.",
                created_at=datetime(2026, 12, 7, tzinfo=timezone.utc),
            )
            mem = UserMemory(category="career_goal", memory="Wants to become an AI Backend Engineer")
            db.add_all([resume, jd, resource, mem])
            db.commit()
            db.refresh(resume)
            db.refresh(jd)
            db.refresh(resource)
            db.refresh(mem)
            self.resume_id = resume.id
            self.jd_id = jd.id
            self.resource = resource
            self.mem = mem
        finally:
            db.close()

        self.rag_service = RAGService(
            session_factory=self.TestingSessionLocal,
            embedding_service=fake_embeddings(),
            uploads_dir=self.temp_path / "uploads",
        )
        # Index resource and memory for RAG-assisted tools
        db = self.TestingSessionLocal()
        try:
            self.rag_service.index_learning_resource(self.resource)
            self.rag_service.index_memory(self.mem)
            self.rag_service.index_all_resumes(db)
        finally:
            db.close()

        self.app = create_app(rag_service=self.rag_service)

        def override_get_db():
            session = self.TestingSessionLocal()
            try:
                yield session
            finally:
                session.close()

        self.app.dependency_overrides[get_db] = override_get_db
        self.mock_ai_service = MagicMock(spec=AIService)
        self.app.state.ai_service = self.mock_ai_service
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.app.dependency_overrides.clear()
        self.rag_service.close()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def test_tool1_structured_resume_analysis(self) -> None:
        payload = {
            "candidate_summary": "Software Engineer experienced with Python, FastAPI, React, and PostgreSQL.",
            "skills": ["Python", "FastAPI", "React", "PostgreSQL", "Docker"],
            "education": ["B.E. in Computer Science"],
            "experience": ["Software Engineer building REST APIs"],
            "projects": ["Career Navigator App using FastAPI and React"],
            "certifications": [],
            "strengths": ["Full-stack Python and React delivery"],
            "areas_for_improvement": ["Add quantifiable impact metrics and certifications if any"],
        }
        self.mock_ai_service.generate.return_value = AIResponse(
            text=f"```json\n{json.dumps(payload)}\n```",
            provider="gemini",
            model="gemini-3.5-flash-lite",
        )

        resp = self.client.post("/tools/resume-analysis", json={"resume_id": self.resume_id})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["resume_id"], self.resume_id)
        self.assertEqual(data["filename"], "candidate_resume.pdf")
        self.assertIn("FastAPI", data["skills"])
        self.assertEqual(data["certifications"], [])
        self.assertEqual(data["provider"], "gemini")

    def test_tool2_job_description_analysis(self) -> None:
        payload = {
            "job_title": "AI Backend Engineer",
            "company": "Veyro Tech",
            "required_skills": ["Python", "FastAPI", "PostgreSQL", "ChromaDB", "Docker"],
            "preferred_skills": ["Kubernetes", "PyTorch"],
            "educational_qualifications": [],
            "required_experience": "2+ years",
            "responsibilities": ["Build AI backend services"],
            "location": "Bengaluru",
            "work_mode": "hybrid",
            "keywords_and_technologies": ["Python", "FastAPI", "ChromaDB", "Docker", "Kubernetes"],
        }
        self.mock_ai_service.generate.return_value = AIResponse(
            text=json.dumps(payload),
            provider="gemini",
            model="gemini-3.5-flash-lite",
        )

        resp = self.client.post(
            "/tools/job-analysis",
            json={"job_description_id": self.jd_id},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["job_description_id"], self.jd_id)
        self.assertEqual(data["job_title"], "AI Backend Engineer")
        self.assertEqual(data["work_mode"], "hybrid")
        self.assertIn("ChromaDB", data["required_skills"])

    def test_tool3_job_match_deterministic_scoring_and_rag(self) -> None:
        # 3 of 5 required matched + 1 partial + 1 missing = (3 + 0.5)/5 = 70.0% required
        # 0 of 2 preferred matched = 0% preferred
        # partial alignment = 60% experience
        # overall = 0.60*70.0 + 0.20*0 + 0.20*60 = 42.0 + 0 + 12.0 = 54.0
        payload = {
            "job_title": "AI Backend Engineer",
            "required_skills_matched": ["Python", "FastAPI", "PostgreSQL"],
            "required_skills_partial": [
                {
                    "skill": "Docker",
                    "resume_evidence": "Listed under Technical Skills",
                    "reason": "Skill listed without production orchestration examples",
                }
            ],
            "required_skills_missing": ["ChromaDB"],
            "preferred_skills_matched": [],
            "preferred_skills_partial": [],
            "preferred_skills_missing": ["Kubernetes", "PyTorch"],
            "relevant_experience_evidence": ["Built REST APIs with Python, FastAPI, and PostgreSQL"],
            "relevant_project_evidence": ["Career Navigator App using FastAPI and React"],
            "experience_alignment": "partial",
            "explanation": "Strong Python/FastAPI backend match; missing ChromaDB and preferred ML/K8s skills.",
        }
        self.mock_ai_service.generate.return_value = AIResponse(
            text=json.dumps(payload),
            provider="gemini",
            model="gemini-3.5-flash-lite",
        )

        resp = self.client.post(
            "/tools/job-match",
            json={
                "resume_id": self.resume_id,
                "job_description_id": self.jd_id,
                "use_rag": True,
            },
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["overall_match_score"], 54.0)
        self.assertEqual(data["score_breakdown"]["required_skills_score"], 70.0)
        self.assertIn("Python", data["matching_skills"])
        self.assertIn("ChromaDB", data["missing_skills"])
        self.assertEqual(len(data["partially_matching_skills"]), 1)
        self.assertGreater(len(data["rag_sources"]), 0)

    def test_tool4_skill_gap_distinguishes_resume_from_ai_suggestions(self) -> None:
        payload = {
            "existing_skills_from_resume": ["Python", "FastAPI", "PostgreSQL", "Docker"],
            "existing_skills_from_memories": ["Goal: AI Backend Engineer"],
            "required_skills_from_job": ["Python", "FastAPI", "ChromaDB"],
            "ai_inferred_role_skills": ["Prompt Evaluation", "API Observability"],
            "missing_skills": [
                {
                    "skill": "ChromaDB",
                    "source": "job_description",
                    "priority": "high",
                    "gap_explanation": "Required by target JD and not listed in resume.",
                    "suggested_learning_direction": "Build a persistent ChromaDB retrieval service.",
                },
                {
                    "skill": "Prompt Evaluation",
                    "source": "ai_suggested_for_role",
                    "priority": "medium",
                    "gap_explanation": "Recommended for reliable AI backend systems.",
                    "suggested_learning_direction": "Add automated eval datasets for RAG accuracy.",
                },
            ],
            "summary": "Core Python API skills exist; focus on ChromaDB and AI observability.",
        }
        self.mock_ai_service.generate.return_value = AIResponse(
            text=json.dumps(payload),
            provider="gemini",
            model="gemini-3.5-flash-lite",
        )

        resp = self.client.post(
            "/tools/skill-gap",
            json={
                "resume_id": self.resume_id,
                "target_role": "AI Backend Engineer",
                "job_description_id": self.jd_id,
            },
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("Python", data["existing_skills_from_resume"])
        self.assertIn("Prompt Evaluation", data["ai_inferred_role_skills"])
        self.assertEqual(data["missing_skills"][0]["source"], "job_description")
        self.assertEqual(data["missing_skills"][1]["source"], "ai_suggested_for_role")
        self.assertGreater(len(data["rag_sources"]), 0)

    def test_tool5_career_roadmap_uses_rag_and_returns_phases(self) -> None:
        payload = {
            "current_skills_from_resume": ["Python", "FastAPI", "PostgreSQL"],
            "identified_skill_gaps": ["ChromaDB", "Kubernetes"],
            "phases": [
                {
                    "phase_number": 1,
                    "title": "Vector Databases & RAG Foundations",
                    "duration_weeks": 3,
                    "learning_goals": ["Master embeddings and persistent vector search"],
                    "topics_to_study": ["ChromaDB collections", "Chunking & cosine similarity"],
                    "practical_tasks": ["Index sample PDFs into ChromaDB"],
                    "mini_projects": ["Resume semantic search API in FastAPI"],
                    "expected_outcomes": ["Working grounded retrieval endpoint"],
                },
                {
                    "phase_number": 2,
                    "title": "Containerization & Production Deployment",
                    "duration_weeks": 3,
                    "learning_goals": ["Deploy containerized AI services"],
                    "topics_to_study": ["Docker multi-stage builds", "Kubernetes basics"],
                    "practical_tasks": ["Containerize FastAPI + ChromaDB"],
                    "mini_projects": ["Dockerized RAG microservice"],
                    "expected_outcomes": ["Reproducible deployment pipeline"],
                },
            ],
        }
        self.mock_ai_service.generate.return_value = AIResponse(
            text=json.dumps(payload),
            provider="gemini",
            model="gemini-3.5-flash-lite",
        )

        resp = self.client.post(
            "/tools/career-roadmap",
            json={
                "resume_id": self.resume_id,
                "target_role": "AI Backend Engineer",
                "skill_gaps": ["ChromaDB", "Kubernetes"],
                "timeline_weeks": 6,
            },
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["total_weeks"], 6)
        self.assertEqual(len(data["phases"]), 2)
        self.assertIn("Resume semantic search API in FastAPI", data["phases"][0]["mini_projects"])
        self.assertGreater(len(data["rag_sources"]), 0)

    def test_tool6_interview_prep_grounded_without_fabrication(self) -> None:
        payload = {
            "job_title": "AI Backend Engineer",
            "technical_questions": [
                {
                    "question": "How would you design a FastAPI service backed by PostgreSQL and ChromaDB?",
                    "focus_area": "Backend & Vector Architecture",
                    "sample_answer_guidance": "Reference your FastAPI Career Navigator project and explain separation of SQLite/Postgres metadata vs ChromaDB embeddings.",
                    "missing_info_note": "Candidate should provide concrete latency or throughput benchmarks if measured.",
                }
            ],
            "hr_questions": [
                {
                    "question": "Why are you transitioning toward AI Backend Engineering?",
                    "focus_area": "Career Motivation",
                    "sample_answer_guidance": "Connect your REST API and Career Navigator project background to building AI systems.",
                    "missing_info_note": "Candidate should share personal motivation and team collaboration examples.",
                }
            ],
            "project_and_experience_questions": [
                {
                    "question": "Walk through the architecture of your Career Navigator App.",
                    "focus_area": "Project Deep Dive",
                    "sample_answer_guidance": "Explain the FastAPI backend and React frontend structure.",
                    "missing_info_note": "Candidate should specify user count, deployment environment, and challenges solved.",
                }
            ],
            "concept_questions": [
                {
                    "question": "What is cosine similarity and why is it used in vector retrieval?",
                    "focus_area": "RAG Fundamentals",
                    "sample_answer_guidance": "Explain directional similarity independent of vector magnitude.",
                    "missing_info_note": None,
                }
            ],
            "areas_to_prepare": ["ChromaDB indexing internals", "Kubernetes basics", "Quantified project metrics"],
        }
        self.mock_ai_service.generate.return_value = AIResponse(
            text=json.dumps(payload),
            provider="gemini",
            model="gemini-3.5-flash-lite",
        )

        resp = self.client.post(
            "/tools/interview-prep",
            json={"resume_id": self.resume_id, "job_description_id": self.jd_id},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(len(data["technical_questions"]), 1)
        self.assertEqual(len(data["hr_questions"]), 1)
        self.assertEqual(len(data["project_and_experience_questions"]), 1)
        self.assertEqual(len(data["concept_questions"]), 1)
        self.assertIsNotNone(data["technical_questions"][0]["missing_info_note"])
        self.assertIn("ChromaDB indexing internals", data["areas_to_prepare"])

    def test_invalid_inputs_and_malformed_json_errors(self) -> None:
        # Missing resume ID -> 404
        r1 = self.client.post("/tools/resume-analysis", json={"resume_id": 9999})
        self.assertEqual(r1.status_code, 404)

        # Missing both resume_id and resume_text -> 400
        r2 = self.client.post("/tools/resume-analysis", json={})
        self.assertEqual(r2.status_code, 400)

        # Missing job_description_id -> 404
        r3 = self.client.post("/tools/job-analysis", json={"job_description_id": 9999})
        self.assertEqual(r3.status_code, 404)

        # Empty target_role -> 422
        r4 = self.client.post(
            "/tools/skill-gap",
            json={"resume_id": self.resume_id, "target_role": ""},
        )
        self.assertEqual(r4.status_code, 422)

        # Malformed AI JSON -> 502 controlled error
        self.mock_ai_service.generate.return_value = AIResponse(
            text="Not valid JSON at all",
            provider="gemini",
            model="gemini-3.5-flash-lite",
        )
        r5 = self.client.post("/tools/job-analysis", json={"job_description": "Python dev"})
        self.assertEqual(r5.status_code, 502)

    def test_tool_provider_failover_to_groq_and_total_failure_503(self) -> None:
        mock_gemini = MagicMock()
        mock_gemini.interactions.create.side_effect = TimeoutError("gemini timeout")

        jd_json = json.dumps(
            {
                "job_title": "Backend Engineer",
                "company": None,
                "required_skills": ["Python"],
                "preferred_skills": [],
                "educational_qualifications": [],
                "required_experience": None,
                "responsibilities": ["Build APIs"],
                "location": None,
                "work_mode": None,
                "keywords_and_technologies": ["Python"],
            }
        )
        msg = MagicMock()
        msg.content = jd_json
        choice = MagicMock()
        choice.message = msg
        completion = MagicMock()
        completion.choices = [choice]

        mock_groq = MagicMock()
        mock_groq.chat.completions.create.return_value = completion

        self.app.state.ai_service = AIService(
            providers={
                "gemini": GeminiProvider(client=mock_gemini),
                "groq": GroqProvider(client=mock_groq, model="llama-3.3-70b-versatile"),
            },
            primary_name="gemini",
            fallback_name="groq",
        )

        ok_resp = self.client.post(
            "/tools/job-analysis",
            json={"job_description": "Looking for a Python Backend Engineer to build APIs."},
        )
        self.assertEqual(ok_resp.status_code, 200)
        self.assertEqual(ok_resp.json()["provider"], "groq")

        # Both providers failing -> 503
        mock_ai = MagicMock(spec=AIService)
        mock_ai.generate.side_effect = AllProvidersFailedError("Both providers unavailable.")
        self.app.state.ai_service = mock_ai
        fail_resp = self.client.post(
            "/tools/resume-analysis",
            json={"resume_id": self.resume_id},
        )
        self.assertEqual(fail_resp.status_code, 503)


if __name__ == "__main__":
    unittest.main(verbosity=2)
