"""FastAPI entry point for VEYRO AI backend."""

from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path
import threading
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.database import SessionLocal, run_migrations
from app.rate_limit import AIRateLimitMiddleware
from app.routers import agent, applications, chat, jobs, memory, rag, resume, tools, voice, workspace
from app.services.agent import CareerAgent
from app.services.ai_provider import AIService
from app.services.job_discovery import JobDiscoveryService
from app.services.rag_service import RAGService
from app.services.retrieval_service import RetrievalService

# Load backend/.env early so all modules see configured environment variables.
_BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(_BACKEND_DIR / ".env")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

# Create or update the schema with Alembic (see backend/migrations/).
run_migrations()

logger = logging.getLogger("veyro.main")


def _sync_rag_index(rag_service: RAGService) -> None:
    """Repair drift between stored documents and the knowledge index. Runs off the request path."""
    db = SessionLocal()
    try:
        rag_service.sync_with_database(db)
    except Exception as exc:
        logger.warning("RAG startup sync skipped (%s).", type(exc).__name__)
    finally:
        db.close()


def create_app(rag_service: Optional[RAGService] = None) -> FastAPI:
    """Construct and configure the VEYRO AI FastAPI application."""
    resolved_rag_service = rag_service if rag_service is not None else RAGService()
    # Only the real app (not tests that pass their own RAG service) syncs at startup.
    sync_on_startup = rag_service is None and os.getenv(
        "RAG_SYNC_ON_STARTUP", "true"
    ).strip().lower() not in {"0", "false", "no"}

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if sync_on_startup:
            # In a thread so re-embedding documents doesn't delay startup.
            threading.Thread(
                target=_sync_rag_index, args=(resolved_rag_service,), daemon=True
            ).start()
        yield

    application = FastAPI(
        title="VEYRO AI Backend",
        description="AI Career Navigator API with Groq/Gemini, RAG over Postgres (pgvector) or SQLite.",
        version="2.0.0",
        lifespan=lifespan,
    )

    # Added first so CORS wraps it and 429 responses still carry CORS headers.
    application.add_middleware(AIRateLimitMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.state.ai_service = AIService()
    application.state.rag_service = resolved_rag_service
    application.state.retrieval_service = RetrievalService(resolved_rag_service)
    application.state.job_discovery_service = JobDiscoveryService()
    application.state.career_agent = CareerAgent()

    application.include_router(chat.router)
    application.include_router(memory.router)
    application.include_router(resume.router)
    application.include_router(rag.router)
    application.include_router(tools.router)
    application.include_router(agent.router)
    application.include_router(jobs.router)
    application.include_router(applications.router)
    application.include_router(voice.router)
    application.include_router(workspace.router)

    @application.get("/health")
    def health_check() -> dict:
        """Return safe service health and provider configuration status."""
        return {
            "status": "ok",
            **application.state.ai_service.get_status(),
        }

    return application


app = create_app()
