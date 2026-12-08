"""Chat endpoint router for VEYRO AI with selective, grounded RAG retrieval."""

import logging
import re
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.database import get_current_user_id, get_db, session_user_id, user_session
from app.models import Resume
from app.schemas import ChatRequest, ChatResponse, SourceReference, format_history
from app.services.ai_provider import (
    AIService,
    AllProvidersFailedError,
    NonRecoverableAIError,
)
from app.services.career_tools_common import fetch_memory_context
from app.services.memory_extractor import extract_memories, looks_like_self_statement
from app.services.memory_service import save_memory
from app.services.rag_service import RAGService
from app.services.retrieval_service import RetrievalService, RetrievedChunk

logger = logging.getLogger("veyro.chat")

router = APIRouter(tags=["chat"])

_CHAT_SYSTEM_PROMPT = (
    "You are VEYRO AI, a grounded AI Career Navigator. "
    "Help users explore career paths, analyze skill gaps, improve resumes, and plan learning roadmaps.\n\n"
    "Strict Grounding Rules:\n"
    "1. Use ONLY the retrieved evidence as factual evidence about the user's resume, "
    "skills, background, or target job descriptions. Saved memories are things the user said "
    "in chat; treat them as unverified context, never as proof of a skill.\n"
    "2. Do NOT invent resume qualifications, past jobs, degrees, or job requirements that are not present.\n"
    "3. If requested information is missing from the retrieved sources, clearly state that it is unavailable.\n"
    "4. Explicitly distinguish between Retrieved Facts (what the evidence states) and AI Recommendations "
    "(your advice and next steps)."
)

_SMALL_TALK_EXACT = {
    "hi",
    "hello",
    "hey",
    "hiya",
    "yo",
    "good morning",
    "good afternoon",
    "good evening",
    "thanks",
    "thank you",
    "thx",
    "ok",
    "okay",
    "cool",
    "great",
    "bye",
    "goodbye",
    "see you",
    "how are you",
    "who are you",
    "what can you do",
}


def should_retrieve(message: str) -> bool:
    """Decide whether a user message warrants vector retrieval."""
    normalized = re.sub(r"[^\w\s]", "", (message or "").lower()).strip()
    if not normalized:
        return False
    if normalized in _SMALL_TALK_EXACT:
        return False
    # Single non-substantive greeting word
    tokens = normalized.split()
    if len(tokens) == 1 and tokens[0] in {"hi", "hello", "hey", "thanks", "bye", "ok"}:
        return False
    return True


def get_ai_service_from_request(request: Request) -> AIService:
    """Retrieve the shared AIService from FastAPI application state."""
    return request.app.state.ai_service


def get_optional_retrieval_service(
    request: Request, user_id: int = Depends(get_current_user_id)
) -> Optional[RetrievalService]:
    """The app's RetrievalService bound to the current user, if configured."""
    service = getattr(request.app.state, "retrieval_service", None)
    return service.for_user(user_id) if service is not None else None


def get_optional_rag_service(request: Request) -> Optional[RAGService]:
    """Retrieve RAGService if configured on app state."""
    return getattr(request.app.state, "rag_service", None)


def _format_evidence_block(chunks: List[RetrievedChunk]) -> str:
    """Format retrieved chunks into a labeled evidence block for the LLM."""
    lines: List[str] = []
    for idx, chunk in enumerate(chunks, start=1):
        label = f"Source {idx} | type={chunk.source_type}"
        if chunk.filename:
            label += f" | file={chunk.filename}"
        if chunk.title and chunk.title != chunk.filename:
            label += f" | title={chunk.title}"
        if chunk.page_number is not None:
            label += f" | page={chunk.page_number}"
        label += f" | relevance={chunk.relevance_score:.2f}"
        lines.append(f"[{label}]\n{chunk.text}")
    return "\n\n".join(lines)


def _extract_and_save_memories(
    ai_service: AIService,
    rag_service: Optional[RAGService],
    db_bind,
    user_id: int,
    question: str,
) -> None:
    """Background task: extract career facts from a chat message and save them.

    Runs after the reply is sent, with its own session, because the request's
    session is closed by then.
    """
    db = user_session(user_id, bind=db_bind)
    try:
        for item in extract_memories(ai_service, question):
            saved = save_memory(db, item["category"], item["memory"])
            if rag_service is not None:
                try:
                    rag_service.index_memory(saved)
                except Exception:
                    pass
    except Exception as exc:
        logger.debug("Skipping automatic memory extraction: %s", type(exc).__name__)
    finally:
        db.close()


@router.post("/chat", response_model=ChatResponse)
def chat_with_veyro(
    payload: ChatRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service_from_request),
    retrieval_service: Optional[RetrievalService] = Depends(get_optional_retrieval_service),
    rag_service: Optional[RAGService] = Depends(get_optional_rag_service),
) -> ChatResponse:
    """Generate a grounded career assistant reply using selective RAG and saved memories."""
    question = payload.message.strip()
    if not question:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Message must not be empty.",
        )

    active_resume_id = payload.resume_id
    if active_resume_id is None:
        latest = db.query(Resume.id).order_by(Resume.id.desc()).first()
        active_resume_id = latest[0] if latest else None

    retrieved_chunks: List[RetrievedChunk] = []
    use_rag = should_retrieve(question) and retrieval_service is not None
    if use_rag:
        try:
            retrieved_chunks = retrieval_service.search(
                question, active_resume_id=active_resume_id
            )
        except Exception as exc:
            logger.warning("RAG retrieval skipped due to error: %s", type(exc).__name__)
            retrieved_chunks = []

    memories = fetch_memory_context(db)
    prompt_parts: List[str] = []

    if retrieved_chunks:
        prompt_parts.append(
            "Retrieved Evidence from User Knowledge Base:\n"
            + _format_evidence_block(retrieved_chunks)
        )
    elif use_rag:
        prompt_parts.append(
            "Retrieved Evidence from User Knowledge Base:\n"
            "No matching indexed resume, memory, job description, or learning resource chunks were found for this query. "
            "Do not invent qualifications or job requirements."
        )

    if memories:
        memory_lines = "\n".join(f"- {m}" for m in memories)
        prompt_parts.append(
            "Saved User Profile Memories (stated by the user in chat, not verified):\n"
            + memory_lines
        )

    history_block = format_history(payload.history)
    if history_block:
        prompt_parts.append(history_block)

    prompt_parts.append(f"User Question:\n{question}")
    if retrieved_chunks:
        prompt_parts.append(
            "Response format guidance: Clearly distinguish Retrieved Facts from AI Recommendations."
        )

    full_prompt = "\n\n".join(prompt_parts)

    try:
        ai_response = ai_service.generate(
            full_prompt,
            system_instruction=_CHAT_SYSTEM_PROMPT,
        )
    except NonRecoverableAIError as exc:
        # The AI provider rejected the call (bad key, retired model, ...). That is
        # an upstream problem, so it is a 502, never the provider's own 404/401,
        # which the UI would confuse with "resume not found" or a login problem.
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=exc.message
        ) from exc
    except AllProvidersFailedError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=exc.message,
        ) from exc

    # Memory extraction costs a second LLM call, so it only runs for messages
    # that state something about the user, and after the reply is sent.
    if should_retrieve(question) and looks_like_self_statement(question):
        background_tasks.add_task(
            _extract_and_save_memories, ai_service, rag_service, db.get_bind(), session_user_id(db), question
        )

    sources = [
        SourceReference(
            source_type=chunk.source_type,
            source_id=chunk.source_id,
            filename=chunk.filename,
            title=chunk.title,
            page_number=chunk.page_number,
            chunk_index=chunk.chunk_index,
            relevance_score=chunk.relevance_score,
        )
        for chunk in retrieved_chunks
    ]

    return ChatResponse(
        reply=ai_response.text,
        answer=ai_response.text,
        sources=sources,
        used_rag=bool(retrieved_chunks),
        provider=ai_response.provider,
        model=ai_response.model,
    )
