"""Phase 4 unit and integration tests for the Agentic AI Career Agent."""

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


def _make_groq_completion(text: str) -> MagicMock:
    msg = MagicMock()
    msg.content = text
    choice = MagicMock()
    choice.message = msg
    completion = MagicMock()
    completion.choices = [choice]
    return completion


class TestPhase4CareerAgent(unittest.TestCase):
    """Verify Phase 4 CareerAgent orchestration, tools, safety limits, RAG, and failover."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.temp_path = Path(self.temp_dir.name)
        db_file = self.temp_path / "test_phase4.db"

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
                    "PROFESSIONAL SUMMARY\nPython Backend Developer with FastAPI, PostgreSQL, and React.\n"
                    "TECHNICAL SKILLS\nPython, FastAPI, PostgreSQL, React, Docker\n"
                    "PROJECTS\nVEYRO Career API built with FastAPI.\n"
                    "EDUCATION\nB.E. in Computer Science"
                ),
            )
            jd = JobDescription(
                title="Python Developer",
                company="Acme AI",
                description=(
                    "Looking for a Python Developer experienced in FastAPI, PostgreSQL, "
                    "Docker, and Kubernetes."
                ),
                created_at=datetime(2026, 12, 7, tzinfo=timezone.utc),
            )
            resource = LearningResource(
                title="Kubernetes & FastAPI Production Guide",
                filename="k8s_fastapi.md",
                source_info="Engineering Handbook",
                content="Learn Kubernetes pods, services, and Docker deployment for Python FastAPI apps.",
                created_at=datetime(2026, 12, 7, tzinfo=timezone.utc),
            )
            mem = UserMemory(category="career_goal", memory="Wants to become a Python AI Engineer")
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
        db = self.TestingSessionLocal()
        try:
            self.rag_service.index_all_resumes(db)
            self.rag_service.index_memory(self.mem)
            self.rag_service.index_learning_resource(self.resource)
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

    def test_list_agent_tools_registry(self) -> None:
        resp = self.client.get("/agent/tools")
        self.assertEqual(resp.status_code, 200)
        names = {t["name"] for t in resp.json()["tools"]}
        self.assertEqual(
            names,
            {
                "analyze_resume",
                "analyze_job_description",
                "match_resume_to_job",
                "analyze_skill_gaps",
                "generate_career_roadmap",
                "prepare_interview",
                "search_knowledge",
                "discover_jobs",
                "list_applications",
            },
        )

    def test_simple_greeting_and_general_question_without_tools(self) -> None:
        # Greeting skips RAG and calls 0 tools
        self.mock_ai_service.generate.return_value = AIResponse(
            text=json.dumps(
                {
                    "action": "final_answer",
                    "thought": "Greeting needs no tools or retrieval.",
                    "answer": "Hello! Ask me about your resume, skill gaps, or target jobs.",
                }
            ),
            provider="gemini",
            model="gemini-3.5-flash-lite",
        )
        greet = self.client.post("/agent/chat", json={"message": "Hello"})
        self.assertEqual(greet.status_code, 200)
        gdata = greet.json()
        self.assertTrue(gdata["success"])
        self.assertEqual(gdata["tools_used"], [])
        self.assertFalse(gdata["used_rag"])
        self.assertEqual(gdata["sources"], [])

    def test_resume_analysis_tool_selection(self) -> None:
        self.mock_ai_service.generate.side_effect = [
            AIResponse(
                text=json.dumps(
                    {
                        "action": "call_tool",
                        "thought": "User wants a summary of their resume.",
                        "tool_name": "analyze_resume",
                        "arguments": {"resume_id": self.resume_id},
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            AIResponse(
                text=json.dumps(
                    {
                        "candidate_summary": "Python Backend Developer with FastAPI, PostgreSQL, and React.",
                        "skills": ["Python", "FastAPI", "PostgreSQL", "React", "Docker"],
                        "education": ["B.E. in Computer Science"],
                        "experience": ["Python Backend Developer"],
                        "projects": ["VEYRO Career API built with FastAPI"],
                        "certifications": [],
                        "strengths": ["Backend API development"],
                        "areas_for_improvement": ["Add quantifiable metrics"],
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            AIResponse(
                text=json.dumps(
                    {
                        "action": "final_answer",
                        "thought": "Synthesize observed resume analysis.",
                        "answer": "Your resume highlights Python, FastAPI, PostgreSQL, React, and Docker.",
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
        ]

        resp = self.client.post(
            "/agent/chat",
            json={"message": "Analyze my uploaded resume", "resume_id": self.resume_id},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["tools_used"], ["analyze_resume"])
        self.assertIn("FastAPI", data["answer"])

    def test_job_description_analysis_tool_selection(self) -> None:
        self.mock_ai_service.generate.side_effect = [
            AIResponse(
                text=json.dumps(
                    {
                        "action": "call_tool",
                        "thought": "Extract structured requirements from the job description.",
                        "tool_name": "analyze_job_description",
                        "arguments": {"job_description": "Senior Python FastAPI Engineer at Acme."},
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            AIResponse(
                text=json.dumps(
                    {
                        "job_title": "Senior Python FastAPI Engineer",
                        "company": "Acme",
                        "required_skills": ["Python", "FastAPI"],
                        "preferred_skills": [],
                        "educational_qualifications": [],
                        "required_experience": None,
                        "responsibilities": [],
                        "location": None,
                        "work_mode": None,
                        "keywords_and_technologies": ["Python", "FastAPI"],
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            AIResponse(
                text=json.dumps(
                    {
                        "action": "final_answer",
                        "thought": "Report JD analysis.",
                        "answer": "This role at Acme requires Python and FastAPI.",
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
        ]

        resp = self.client.post(
            "/agent/chat",
            json={"message": "Analyze this job description: Senior Python FastAPI Engineer at Acme."},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["tools_used"], ["analyze_job_description"])

    def test_multi_tool_matching_skill_gap_and_roadmap_workflow_with_rag(self) -> None:
        self.mock_ai_service.generate.side_effect = [
            # Step 1: call match_resume_to_job
            AIResponse(
                text=json.dumps(
                    {
                        "action": "call_tool",
                        "thought": "Check suitability against the Python Developer JD.",
                        "tool_name": "match_resume_to_job",
                        "arguments": {
                            "resume_id": self.resume_id,
                            "job_description_id": self.jd_id,
                        },
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            # Tool output for match_resume_to_job
            AIResponse(
                text=json.dumps(
                    {
                        "job_title": "Python Developer",
                        "required_skills_matched": ["Python", "FastAPI", "PostgreSQL", "Docker"],
                        "required_skills_partial": [],
                        "required_skills_missing": ["Kubernetes"],
                        "preferred_skills_matched": [],
                        "preferred_skills_partial": [],
                        "preferred_skills_missing": [],
                        "relevant_experience_evidence": ["Python Backend Developer"],
                        "relevant_project_evidence": ["VEYRO Career API built with FastAPI"],
                        "experience_alignment": "strong",
                        "explanation": "Strong match on Python, FastAPI, PostgreSQL, Docker; missing Kubernetes.",
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            # Step 2: call analyze_skill_gaps
            AIResponse(
                text=json.dumps(
                    {
                        "action": "call_tool",
                        "thought": "Analyze specific gaps for Python Developer.",
                        "tool_name": "analyze_skill_gaps",
                        "arguments": {
                            "target_role": "Python Developer",
                            "resume_id": self.resume_id,
                            "job_description_id": self.jd_id,
                        },
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            # Tool output for analyze_skill_gaps
            AIResponse(
                text=json.dumps(
                    {
                        "existing_skills_from_resume": ["Python", "FastAPI", "PostgreSQL", "Docker"],
                        "existing_skills_from_memories": ["Goal: Python AI Engineer"],
                        "required_skills_from_job": ["Python", "FastAPI", "PostgreSQL", "Docker", "Kubernetes"],
                        "ai_inferred_role_skills": ["CI/CD"],
                        "missing_skills": [
                            {
                                "skill": "Kubernetes",
                                "source": "job_description",
                                "priority": "high",
                                "gap_explanation": "Required by JD and absent from resume.",
                                "suggested_learning_direction": "Deploy containerized FastAPI services on Kubernetes.",
                            }
                        ],
                        "summary": "Main missing requirement is Kubernetes.",
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            # Step 3: call generate_career_roadmap
            AIResponse(
                text=json.dumps(
                    {
                        "action": "call_tool",
                        "thought": "Create a learning roadmap for Kubernetes.",
                        "tool_name": "generate_career_roadmap",
                        "arguments": {
                            "target_role": "Python Developer",
                            "skill_gaps": ["Kubernetes"],
                            "timeline_weeks": 4,
                        },
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            # Tool output for generate_career_roadmap
            AIResponse(
                text=json.dumps(
                    {
                        "current_skills_from_resume": ["Python", "FastAPI", "Docker"],
                        "identified_skill_gaps": ["Kubernetes"],
                        "phases": [
                            {
                                "phase_number": 1,
                                "title": "Kubernetes for FastAPI Services",
                                "duration_weeks": 4,
                                "learning_goals": ["Deploy FastAPI containers on Kubernetes"],
                                "topics_to_study": ["Pods", "Deployments", "Services"],
                                "practical_tasks": ["Write k8s manifests for VEYRO API"],
                                "mini_projects": ["Deploy FastAPI + Postgres to local k8s"],
                                "expected_outcomes": ["Working k8s deployment"],
                            }
                        ],
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            # Step 4: final answer
            AIResponse(
                text=json.dumps(
                    {
                        "action": "final_answer",
                        "thought": "Combine match score, skill gap, and roadmap.",
                        "answer": (
                            "You are an 85.0% match for the Python Developer role (strong in Python, "
                            "FastAPI, PostgreSQL, and Docker). Your main gap is Kubernetes, and your "
                            "4-week roadmap focuses on deploying FastAPI services to Kubernetes."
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
                "message": "Am I suitable for a Python developer job, and what should I learn?",
                "resume_id": self.resume_id,
                "job_description_id": self.jd_id,
            },
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["success"])
        self.assertEqual(
            data["tools_used"],
            ["match_resume_to_job", "analyze_skill_gaps", "generate_career_roadmap"],
        )
        self.assertTrue(data["used_rag"])
        self.assertGreater(len(data["sources"]), 0)
        self.assertIn("85.0%", data["answer"])

    def test_duplicate_tool_call_prevention(self) -> None:
        self.mock_ai_service.generate.side_effect = [
            AIResponse(
                text=json.dumps(
                    {
                        "action": "call_tool",
                        "thought": "Call search_knowledge once.",
                        "tool_name": "search_knowledge",
                        "arguments": {"query": "FastAPI Kubernetes", "top_k": 3},
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            # Model attempts exact same tool call again
            AIResponse(
                text=json.dumps(
                    {
                        "action": "call_tool",
                        "thought": "Retry same search.",
                        "tool_name": "search_knowledge",
                        "arguments": {"query": "FastAPI Kubernetes", "top_k": 3},
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            AIResponse(
                text=json.dumps(
                    {
                        "action": "final_answer",
                        "thought": "Use already retrieved data.",
                        "answer": "Retrieved FastAPI and Kubernetes study materials.",
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
        ]

        resp = self.client.post(
            "/agent/chat",
            json={"message": "Find my Kubernetes notes"},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["tools_used"], ["search_knowledge"])
        statuses = [s["status"] for s in data["execution_steps"]]
        self.assertIn("skipped_duplicate", statuses)

    def test_max_steps_limit_triggers_synthesis(self) -> None:
        self.mock_ai_service.generate.side_effect = [
            # Step 1: call search_knowledge
            AIResponse(
                text=json.dumps(
                    {
                        "action": "call_tool",
                        "thought": "Search resume.",
                        "tool_name": "search_knowledge",
                        "arguments": {"query": "Python skills", "top_k": 2},
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            # Step 2 (max_steps=2): tries to call another tool instead of final_answer
            AIResponse(
                text=json.dumps(
                    {
                        "action": "call_tool",
                        "thought": "Search again with new query.",
                        "tool_name": "search_knowledge",
                        "arguments": {"query": "Docker experience", "top_k": 2},
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            # Step 3: Forced synthesis after hitting max_steps=2
            AIResponse(
                text="Synthesized answer: Your knowledge base shows Python, FastAPI, and Docker skills.",
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
        ]

        resp = self.client.post(
            "/agent/chat",
            json={"message": "What Python and Docker skills do I have?", "max_steps": 2},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["status"], "completed_max_steps")
        self.assertIn("Synthesized answer", data["answer"])
        self.assertEqual(data["execution_steps"][-1]["action"], "synthesis")

    def test_invalid_tool_name_malformed_args_and_tool_failure_handled_safely(self) -> None:
        self.mock_ai_service.generate.side_effect = [
            # 1. Invalid tool name
            AIResponse(
                text=json.dumps(
                    {
                        "action": "call_tool",
                        "thought": "Try prohibited shell tool.",
                        "tool_name": "run_shell_command",
                        "arguments": {"cmd": "dir"},
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            # 2. Malformed arguments
            AIResponse(
                text=json.dumps(
                    {
                        "action": "call_tool",
                        "thought": "Missing required target_role.",
                        "tool_name": "analyze_skill_gaps",
                        "arguments": "not-a-dict",
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            # 3. Valid tool call that fails (nonexistent resume_id=9999)
            AIResponse(
                text=json.dumps(
                    {
                        "action": "call_tool",
                        "thought": "Try nonexistent resume.",
                        "tool_name": "analyze_resume",
                        "arguments": {"resume_id": 9999},
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            # 4. Graceful final answer
            AIResponse(
                text=json.dumps(
                    {
                        "action": "final_answer",
                        "thought": "Explain missing resume gracefully.",
                        "answer": "Resume 9999 was not found. Please select an uploaded resume.",
                    }
                ),
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
        ]

        resp = self.client.post(
            "/agent/chat",
            json={"message": "Analyze resume 9999", "max_steps": 5},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["success"])
        statuses = [s["status"] for s in data["execution_steps"]]
        self.assertIn("invalid_tool", statuses)
        self.assertIn("error", statuses)
        self.assertIn("not found", data["answer"])

    def test_agent_gemini_to_groq_fallback_and_both_failing(self) -> None:
        mock_gemini = MagicMock()
        mock_gemini.interactions.create.side_effect = TimeoutError("gemini timeout")

        mock_groq = MagicMock()
        mock_groq.chat.completions.create.return_value = _make_groq_completion(
            json.dumps(
                {
                    "action": "final_answer",
                    "thought": "Answered via Groq fallback.",
                    "answer": "Grounded fallback reply from Groq.",
                }
            )
        )

        self.app.state.ai_service = AIService(
            providers={
                "gemini": GeminiProvider(client=mock_gemini),
                "groq": GroqProvider(client=mock_groq, model="llama-3.3-70b-versatile"),
            },
            primary_name="gemini",
            fallback_name="groq",
        )

        ok_resp = self.client.post(
            "/agent/chat",
            json={"message": "Summarize my career focus as a Python AI Engineer"},
        )
        self.assertEqual(ok_resp.status_code, 200)
        ok_data = ok_resp.json()
        self.assertTrue(ok_data["success"])
        self.assertEqual(ok_data["provider"], "groq")
        self.assertTrue(ok_data["used_rag"])

        # Both providers failing -> controlled HTTP 503 with structured response
        failing_ai = MagicMock(spec=AIService)
        failing_ai.generate.side_effect = AllProvidersFailedError("Both providers failed.")
        self.app.state.ai_service = failing_ai

        fail_resp = self.client.post(
            "/agent/chat",
            json={"message": "Hello"},
        )
        self.assertEqual(fail_resp.status_code, 503)
        fail_data = fail_resp.json()
        self.assertFalse(fail_data["success"])
        self.assertEqual(fail_data["status"], "provider_unavailable")
        self.assertIn("temporarily unavailable", fail_data["answer"].lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
