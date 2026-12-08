"""Phase 1 unit and integration tests for VEYRO AI backend."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from google.genai import errors as genai_errors
import groq
import httpx
import httpx2
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import Base, get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from tests.support import fake_embeddings, user_sessionmaker  # noqa: E402
from app.routers import resume as resume_router  # noqa: E402
from app.services.ai_provider import (  # noqa: E402
    AIResponse,
    AIService,
    AllProvidersFailedError,
    GeminiProvider,
    GroqProvider,
    NonRecoverableAIError,
)
from app.services.memory_extractor import extract_memories  # noqa: E402
from app.services.rag_service import RAGService  # noqa: E402
from app.services.resume_analyzer import analyze_resume  # noqa: E402
from app.services.resume_parser import extract_text_from_pdf  # noqa: E402


def _make_groq_completion(text: str) -> MagicMock:
    """Create a mock groq ChatCompletion response."""
    message = MagicMock()
    message.content = text
    choice = MagicMock()
    choice.message = message
    completion = MagicMock()
    completion.choices = [choice]
    return completion


def _make_httpx_response(status_code: int) -> httpx.Response:
    """Create an httpx.Response for constructing real groq SDK errors."""
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return httpx.Response(status_code=status_code, request=req)


class TestAIProviderFallback(unittest.TestCase):
    """Verify Gemini primary, Groq fallback, auth handling, and controlled errors."""

    def test_gemini_success_does_not_call_groq(self) -> None:
        mock_gemini_client = MagicMock()
        mock_gemini_client.interactions.create.return_value = MagicMock(
            output_text="Use Python and FastAPI for backend AI engineering."
        )
        mock_groq_client = MagicMock()

        gemini = GeminiProvider(client=mock_gemini_client, model="gemini-3.5-flash-lite")
        groq_provider = GroqProvider(
            client=mock_groq_client,
            model="llama-3.3-70b-versatile",
        )
        service = AIService(
            providers={"gemini": gemini, "groq": groq_provider},
            primary_name="gemini",
            fallback_name="groq",
        )

        result = service.generate("Career advice?")
        self.assertEqual(result.provider, "gemini")
        self.assertEqual(result.model, "gemini-3.5-flash-lite")
        self.assertIn("FastAPI", result.text)
        mock_gemini_client.interactions.create.assert_called_once()
        mock_groq_client.chat.completions.create.assert_not_called()

    def test_gemini_timeout_triggers_groq_fallback(self) -> None:
        mock_gemini_client = MagicMock()
        mock_gemini_client.interactions.create.side_effect = httpx2.TimeoutException("timed out")

        mock_groq_client = MagicMock()
        mock_groq_client.chat.completions.create.return_value = _make_groq_completion(
            "Fallback career advice from Groq."
        )

        gemini = GeminiProvider(client=mock_gemini_client, model="gemini-3.5-flash-lite")
        groq_provider = GroqProvider(
            client=mock_groq_client,
            model="llama-3.3-70b-versatile",
        )
        service = AIService(
            providers={"gemini": gemini, "groq": groq_provider},
            primary_name="gemini",
            fallback_name="groq",
        )

        result = service.generate("Help me plan my career", system_instruction="Be concise.")
        self.assertEqual(result.provider, "groq")
        self.assertEqual(result.model, "llama-3.3-70b-versatile")
        self.assertEqual(result.text, "Fallback career advice from Groq.")
        mock_groq_client.chat.completions.create.assert_called_once()

        call_kwargs = mock_groq_client.chat.completions.create.call_args.kwargs
        self.assertEqual(call_kwargs["model"], "llama-3.3-70b-versatile")
        self.assertEqual(
            call_kwargs["messages"],
            [
                {"role": "system", "content": "Be concise."},
                {"role": "user", "content": "Help me plan my career"},
            ],
        )

    def test_gemini_rate_limit_and_server_errors_trigger_groq_fallback(self) -> None:
        for status_code in (429, 500, 503):
            with self.subTest(status_code=status_code):
                mock_gemini_client = MagicMock()
                if status_code >= 500:
                    mock_gemini_client.interactions.create.side_effect = genai_errors.ServerError(
                        status_code, {"error": {"message": "Service unavailable"}}
                    )
                else:
                    mock_gemini_client.interactions.create.side_effect = genai_errors.ClientError(
                        status_code, {"error": {"message": "Rate limit exceeded"}}
                    )

                mock_groq_client = MagicMock()
                mock_groq_client.chat.completions.create.return_value = _make_groq_completion(
                    f"Groq recovered from {status_code}"
                )

                service = AIService(
                    providers={
                        "gemini": GeminiProvider(client=mock_gemini_client),
                        "groq": GroqProvider(client=mock_groq_client),
                    },
                    primary_name="gemini",
                    fallback_name="groq",
                )

                result = service.generate("Hello")
                self.assertEqual(result.provider, "groq")
                self.assertIn(str(status_code), result.text)
                mock_groq_client.chat.completions.create.assert_called_once()

    def test_both_providers_failing_raises_controlled_error(self) -> None:
        mock_gemini_client = MagicMock()
        mock_gemini_client.interactions.create.side_effect = TimeoutError("gemini timeout")

        mock_groq_client = MagicMock()
        mock_groq_client.chat.completions.create.side_effect = groq.InternalServerError(
            "Groq temporarily unavailable",
            response=_make_httpx_response(503),
            body={"error": {"message": "unavailable"}},
        )

        service = AIService(
            providers={
                "gemini": GeminiProvider(client=mock_gemini_client),
                "groq": GroqProvider(client=mock_groq_client),
            },
            primary_name="gemini",
            fallback_name="groq",
        )

        with self.assertRaises(AllProvidersFailedError) as ctx:
            service.generate("Hello")
        self.assertIn("temporarily unavailable", str(ctx.exception).lower())
        self.assertEqual(len(ctx.exception.errors), 2)

    def test_auth_error_does_not_trigger_fallback(self) -> None:
        for status_code, message in (
            (401, "Unauthorized"),
            (403, "Permission denied"),
            (400, "API key not valid. Please pass a valid API key."),
        ):
            with self.subTest(status_code=status_code):
                mock_gemini_client = MagicMock()
                mock_gemini_client.interactions.create.side_effect = genai_errors.ClientError(
                    status_code, {"error": {"message": message}}
                )
                mock_groq_client = MagicMock()

                service = AIService(
                    providers={
                        "gemini": GeminiProvider(client=mock_gemini_client),
                        "groq": GroqProvider(client=mock_groq_client),
                    },
                    primary_name="gemini",
                    fallback_name="groq",
                )

                with self.assertRaises(NonRecoverableAIError):
                    service.generate("Hello")
                mock_groq_client.chat.completions.create.assert_not_called()

    def test_groq_auth_error_classified_as_non_recoverable(self) -> None:
        mock_gemini_client = MagicMock()
        mock_gemini_client.interactions.create.side_effect = TimeoutError("gemini timeout")

        mock_groq_client = MagicMock()
        mock_groq_client.chat.completions.create.side_effect = groq.AuthenticationError(
            "Invalid API key",
            response=_make_httpx_response(401),
            body={"error": {"message": "Invalid API key"}},
        )

        service = AIService(
            providers={
                "gemini": GeminiProvider(client=mock_gemini_client),
                "groq": GroqProvider(client=mock_groq_client),
            },
            primary_name="gemini",
            fallback_name="groq",
        )

        with self.assertRaises(AllProvidersFailedError) as ctx:
            service.generate("Hello")
        self.assertFalse(ctx.exception.errors[1].recoverable)
        self.assertEqual(ctx.exception.errors[1].status_code, 401)

    def test_programming_error_does_not_trigger_fallback(self) -> None:
        mock_gemini_client = MagicMock()
        mock_gemini_client.interactions.create.side_effect = TypeError("unexpected internal bug")
        mock_groq_client = MagicMock()

        service = AIService(
            providers={
                "gemini": GeminiProvider(client=mock_gemini_client),
                "groq": GroqProvider(client=mock_groq_client),
            },
            primary_name="gemini",
            fallback_name="groq",
        )

        with self.assertRaises(TypeError):
            service.generate("Hello")
        mock_groq_client.chat.completions.create.assert_not_called()

    def test_logging_does_not_expose_api_keys(self) -> None:
        secret_gemini = "AIzaTestSecretGeminiKey999"
        secret_groq = "gsk_TestSecretGroqKey888"

        mock_gemini_client = MagicMock()
        mock_gemini_client.interactions.create.side_effect = TimeoutError("timeout")
        mock_groq_client = MagicMock()
        mock_groq_client.chat.completions.create.return_value = _make_groq_completion("OK")

        service = AIService(
            providers={
                "gemini": GeminiProvider(
                    api_key=secret_gemini,
                    client=mock_gemini_client,
                    model="gemini-3.5-flash-lite",
                ),
                "groq": GroqProvider(
                    api_key=secret_groq,
                    model="llama-3.3-70b-versatile",
                    client=mock_groq_client,
                ),
            },
            primary_name="gemini",
            fallback_name="groq",
        )

        with self.assertLogs("veyro.ai_provider", level=logging.INFO) as logs:
            service.generate("Hello")

        joined = "\n".join(logs.output)
        self.assertNotIn(secret_gemini, joined)
        self.assertNotIn(secret_groq, joined)
        self.assertIn("provider=groq", joined)

    def test_legacy_service_functions_with_client_compatibility(self) -> None:
        mock_client = MagicMock()
        mock_client.interactions.create.return_value = MagicMock(
            output_text='[{"category": "skill", "memory": "Knows Python"}]'
        )
        extracted = extract_memories(mock_client, "I know Python.")
        self.assertEqual(extracted, [{"category": "skill", "memory": "Knows Python"}])

        resume_text = extract_text_from_pdf(BACKEND_DIR / "sample_resume.pdf")
        self.assertGreater(len(resume_text), 1000)

        mock_client.interactions.create.return_value = MagicMock(
            output_text="1. Candidate Summary\nStrong software engineer."
        )
        analysis = analyze_resume(mock_client, resume_text)
        self.assertIn("Candidate Summary", analysis)

    def test_default_provider_order_is_groq_primary_gemini_fallback(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AI_PRIMARY_PROVIDER", None)
            os.environ.pop("AI_FALLBACK_PROVIDER", None)
            service = AIService()
            self.assertEqual(service.primary_name, "groq")
            self.assertEqual(service.fallback_name, "gemini")

    def test_groq_primary_success_does_not_call_gemini(self) -> None:
        mock_groq_client = MagicMock()
        mock_groq_client.chat.completions.create.return_value = _make_groq_completion(
            "Use FastAPI and ChromaDB for grounded career search."
        )
        mock_gemini_client = MagicMock()

        service = AIService(
            providers={
                "groq": GroqProvider(client=mock_groq_client, model="llama-3.3-70b-versatile"),
                "gemini": GeminiProvider(client=mock_gemini_client, model="gemini-3.5-flash-lite"),
            },
            primary_name="groq",
            fallback_name="gemini",
        )

        result = service.generate("Career advice?")
        self.assertEqual(result.provider, "groq")
        self.assertEqual(result.model, "llama-3.3-70b-versatile")
        self.assertIn("ChromaDB", result.text)
        mock_groq_client.chat.completions.create.assert_called_once()
        mock_gemini_client.interactions.create.assert_not_called()

    def test_groq_recoverable_failures_trigger_gemini_fallback(self) -> None:
        groq_errors = [
            groq.APITimeoutError(request=httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")),
            groq.RateLimitError(
                "Rate limit exceeded",
                response=_make_httpx_response(429),
                body={"error": {"message": "rate limit"}},
            ),
            groq.InternalServerError(
                "Groq unavailable",
                response=_make_httpx_response(503),
                body={"error": {"message": "unavailable"}},
            ),
        ]
        for err in groq_errors:
            with self.subTest(error=type(err).__name__):
                mock_groq_client = MagicMock()
                mock_groq_client.chat.completions.create.side_effect = err

                mock_gemini_client = MagicMock()
                mock_gemini_client.interactions.create.return_value = MagicMock(
                    output_text="Fallback career advice from Gemini."
                )

                service = AIService(
                    providers={
                        "groq": GroqProvider(client=mock_groq_client, model="llama-3.3-70b-versatile"),
                        "gemini": GeminiProvider(client=mock_gemini_client, model="gemini-3.5-flash-lite"),
                    },
                    primary_name="groq",
                    fallback_name="gemini",
                )

                result = service.generate("Help me plan my career", system_instruction="Be concise.")
                self.assertEqual(result.provider, "gemini")
                self.assertEqual(result.model, "gemini-3.5-flash-lite")
                self.assertEqual(result.text, "Fallback career advice from Gemini.")
                mock_gemini_client.interactions.create.assert_called_once()

    def test_groq_retired_model_falls_back_to_gemini(self) -> None:
        cases = (
            (
                groq.NotFoundError,
                404,
                "The model `llama-3.3-70b-versatile` does not exist or you do not have access to it.",
            ),
            (
                groq.BadRequestError,
                400,
                "The model `llama-3.3-70b-versatile` has been decommissioned and is no longer supported.",
            ),
        )
        for error_cls, status_code, message in cases:
            with self.subTest(status_code=status_code):
                mock_groq_client = MagicMock()
                mock_groq_client.chat.completions.create.side_effect = error_cls(
                    message,
                    response=_make_httpx_response(status_code),
                    body={"error": {"message": message, "code": "model_decommissioned"}},
                )
                mock_gemini_client = MagicMock()
                mock_gemini_client.interactions.create.return_value = MagicMock(
                    output_text="Gemini answered."
                )
                service = AIService(
                    providers={
                        "groq": GroqProvider(client=mock_groq_client, model="llama-3.3-70b-versatile"),
                        "gemini": GeminiProvider(client=mock_gemini_client),
                    },
                    primary_name="groq",
                    fallback_name="gemini",
                )
                result = service.generate("Hello")
                self.assertEqual(result.provider, "gemini")
                self.assertEqual(result.text, "Gemini answered.")

    def test_groq_ordinary_bad_request_does_not_fall_back(self) -> None:
        mock_groq_client = MagicMock()
        mock_groq_client.chat.completions.create.side_effect = groq.BadRequestError(
            "messages must not be empty",
            response=_make_httpx_response(400),
            body={"error": {"message": "messages must not be empty"}},
        )
        mock_gemini_client = MagicMock()
        service = AIService(
            providers={
                "groq": GroqProvider(client=mock_groq_client),
                "gemini": GeminiProvider(client=mock_gemini_client),
            },
            primary_name="groq",
            fallback_name="gemini",
        )
        with self.assertRaises(NonRecoverableAIError):
            service.generate("Hello")
        mock_gemini_client.interactions.create.assert_not_called()

    def test_unconfigured_groq_uses_gemini(self) -> None:
        mock_gemini_client = MagicMock()
        mock_gemini_client.interactions.create.return_value = MagicMock(output_text="From Gemini.")
        service = AIService(
            providers={
                "groq": GroqProvider(api_key=""),
                "gemini": GeminiProvider(client=mock_gemini_client),
            },
            primary_name="groq",
            fallback_name="gemini",
        )
        self.assertEqual(service.generate("Hello").provider, "gemini")

    def test_groq_default_model_is_not_retired(self) -> None:
        with patch.dict(os.environ, {"GROQ_MODEL": ""}):
            self.assertNotEqual(GroqProvider(api_key="x").model, "llama-3.3-70b-versatile")

    def test_groq_auth_error_does_not_trigger_gemini_fallback(self) -> None:
        mock_groq_client = MagicMock()
        mock_groq_client.chat.completions.create.side_effect = groq.AuthenticationError(
            "Invalid API key",
            response=_make_httpx_response(401),
            body={"error": {"message": "Invalid API key"}},
        )
        mock_gemini_client = MagicMock()

        service = AIService(
            providers={
                "groq": GroqProvider(client=mock_groq_client),
                "gemini": GeminiProvider(client=mock_gemini_client),
            },
            primary_name="groq",
            fallback_name="gemini",
        )

        with self.assertRaises(NonRecoverableAIError):
            service.generate("Hello")
        mock_gemini_client.interactions.create.assert_not_called()

    def test_groq_and_gemini_both_failing_raises_controlled_error(self) -> None:
        mock_groq_client = MagicMock()
        mock_groq_client.chat.completions.create.side_effect = groq.RateLimitError(
            "Rate limit exceeded",
            response=_make_httpx_response(429),
            body={"error": {"message": "rate limit"}},
        )
        mock_gemini_client = MagicMock()
        mock_gemini_client.interactions.create.side_effect = TimeoutError("gemini timeout")

        service = AIService(
            providers={
                "groq": GroqProvider(client=mock_groq_client),
                "gemini": GeminiProvider(client=mock_gemini_client),
            },
            primary_name="groq",
            fallback_name="gemini",
        )

        with self.assertRaises(AllProvidersFailedError) as ctx:
            service.generate("Hello")
        self.assertEqual(len(ctx.exception.errors), 2)
        self.assertEqual(ctx.exception.errors[0].provider, "groq")
        self.assertEqual(ctx.exception.errors[1].provider, "gemini")


class TestAPIEndpointsIsolatedDB(unittest.TestCase):
    """Verify FastAPI endpoints against an isolated temporary SQLite database."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        temp_path = Path(self.temp_dir.name)
        db_file = temp_path / "test_veyro.db"
        self.engine = create_engine(
            f"sqlite:///{db_file.as_posix()}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(bind=self.engine)
        self.TestingSessionLocal = user_sessionmaker(self.engine)

        self.rag_service = RAGService(
            session_factory=self.TestingSessionLocal,
            embedding_service=fake_embeddings(),
            uploads_dir=temp_path / "uploads",
        )
        self.app = create_app(rag_service=self.rag_service)

        def override_get_db():
            db = self.TestingSessionLocal()
            try:
                yield db
            finally:
                db.close()

        self.app.dependency_overrides[get_db] = override_get_db
        self.orig_uploads_dir = resume_router.UPLOADS_DIR
        resume_router.UPLOADS_DIR = temp_path / "uploads"

        self.mock_ai_service = MagicMock(spec=AIService)
        self.mock_ai_service.get_status.return_value = {
            "primary_provider": "gemini",
            "fallback_provider": "groq",
            "providers": {
                "gemini": {"configured": True, "model": "gemini-3.5-flash-lite"},
                "groq": {"configured": True, "model": "llama-3.3-70b-versatile"},
            },
        }
        self.app.state.ai_service = self.mock_ai_service
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        resume_router.UPLOADS_DIR = self.orig_uploads_dir
        self.app.dependency_overrides.clear()
        self.rag_service.close()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def test_health_endpoint_does_not_leak_keys(self) -> None:
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["primary_provider"], "gemini")
        self.assertEqual(body["fallback_provider"], "groq")
        self.assertNotIn("GEMINI_API_KEY", json.dumps(body))
        self.assertNotIn("GROQ_API_KEY", json.dumps(body))

    def test_memory_crud_flow(self) -> None:
        create_resp = self.client.post(
            "/memory",
            json={"category": "skill", "memory": "FastAPI"},
        )
        self.assertEqual(create_resp.status_code, 201)
        created = create_resp.json()
        self.assertEqual(created["category"], "skill")
        self.assertEqual(created["memory"], "FastAPI")
        memory_id = created["id"]

        list_resp = self.client.get("/memory")
        self.assertEqual(list_resp.status_code, 200)
        items = list_resp.json()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["id"], memory_id)

        del_resp = self.client.delete(f"/memory/{memory_id}")
        self.assertEqual(del_resp.status_code, 200)
        self.assertEqual(del_resp.json()["deleted_id"], memory_id)

        list_after = self.client.get("/memory")
        self.assertEqual(list_after.json(), [])

    def test_chat_uses_memories_and_handles_provider_failure(self) -> None:
        self.client.post("/memory", json={"category": "career_goal", "memory": "AI Engineer"})

        self.mock_ai_service.generate.side_effect = [
            AIResponse(
                text="Focus on Python, ML fundamentals, and FastAPI systems.",
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
            AIResponse(
                text='[{"category": "interest", "memory": "Interested in AI systems"}]',
                provider="gemini",
                model="gemini-3.5-flash-lite",
            ),
        ]

        resp = self.client.post("/chat", json={"message": "I want to build AI systems"})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("FastAPI", data["reply"])
        self.assertEqual(data["provider"], "gemini")

        self.mock_ai_service.generate.side_effect = AllProvidersFailedError(
            "AI services are temporarily unavailable. Both primary and fallback providers failed."
        )
        fail_resp = self.client.post("/chat", json={"message": "Hello?"})
        self.assertEqual(fail_resp.status_code, 503)
        self.assertIn("temporarily unavailable", fail_resp.json()["detail"].lower())

    def test_upload_rejects_non_pdf_content(self) -> None:
        resp = self.client.post(
            "/upload-resume",
            files={"file": ("fake.pdf", b"MZ not really a pdf", "application/pdf")},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(any(resume_router.UPLOADS_DIR.glob("*.pdf")))

    def test_same_name_uploads_keep_separate_files_and_delete(self) -> None:
        sample_pdf = BACKEND_DIR / "sample_resume.pdf"
        ids = []
        for _ in range(2):
            with sample_pdf.open("rb") as fh:
                resp = self.client.post(
                    "/upload-resume",
                    files={"file": ("resume.pdf", fh, "application/pdf")},
                )
            self.assertEqual(resp.status_code, 200)
            self.assertTrue(resp.json()["indexed"])
            ids.append(resp.json()["id"])
        self.assertEqual(len(list(resume_router.UPLOADS_DIR.glob("resume_*.pdf"))), 2)

        del_resp = self.client.delete(f"/resumes/{ids[0]}")
        self.assertEqual(del_resp.status_code, 200)
        body = del_resp.json()
        self.assertTrue(body["file_deleted"])
        self.assertGreater(body["deleted_chunks"], 0)
        self.assertEqual(len(list(resume_router.UPLOADS_DIR.glob("resume_*.pdf"))), 1)
        self.assertEqual([r["id"] for r in self.client.get("/resumes").json()], [ids[1]])
        self.assertEqual(self.client.delete(f"/resumes/{ids[0]}").status_code, 404)

    def test_resume_upload_list_and_analyze_flow(self) -> None:
        sample_pdf = BACKEND_DIR / "sample_resume.pdf"
        with sample_pdf.open("rb") as fh:
            upload_resp = self.client.post(
                "/upload-resume",
                files={"file": ("sample_resume.pdf", fh, "application/pdf")},
            )
        self.assertEqual(upload_resp.status_code, 200)
        uploaded = upload_resp.json()
        self.assertEqual(uploaded["filename"], "sample_resume.pdf")
        self.assertGreater(uploaded["text_length"], 100)
        resume_id = uploaded["id"]

        list_resp = self.client.get("/resumes")
        self.assertEqual(list_resp.status_code, 200)
        resumes = list_resp.json()
        self.assertEqual(len(resumes), 1)
        self.assertEqual(resumes[0]["id"], resume_id)

        self.mock_ai_service.generate.side_effect = None
        self.mock_ai_service.generate.return_value = AIResponse(
            text="1. Candidate Summary\nStrong full-stack engineer.",
            provider="groq",
            model="llama-3.3-70b-versatile",
        )
        analyze_resp = self.client.post(f"/analyze-resume/{resume_id}")
        self.assertEqual(analyze_resp.status_code, 200)
        analyzed = analyze_resp.json()
        self.assertEqual(analyzed["id"], resume_id)
        self.assertIn("Candidate Summary", analyzed["analysis"])
        self.assertEqual(analyzed["provider"], "groq")


if __name__ == "__main__":
    unittest.main(verbosity=2)
