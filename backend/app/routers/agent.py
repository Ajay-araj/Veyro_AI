"""FastAPI router for the Phase 4 Agentic AI Career Agent."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.database import get_db, get_current_user_id
from app.services.agent import CareerAgent
from app.services.agent_schemas import AgentChatRequest, AgentChatResponse
from app.services.ai_provider import AIService
from app.services.job_discovery import JobDiscoveryService
from app.services.retrieval_service import RetrievalService
from app.schemas import ChatTurn
from app.services import sarvam
from app.services.plain_reply import plain_reply
from app.services.workspace import add_message, get_or_create_conversation, recent_history, shown_job_urls

router = APIRouter(prefix="/agent", tags=["agent"])


def get_ai_service(request: Request) -> AIService:
    """Retrieve the shared AIService from FastAPI app state."""
    return request.app.state.ai_service


def get_optional_retrieval_service(
    request: Request, user_id: int = Depends(get_current_user_id)
) -> Optional[RetrievalService]:
    """The app's RetrievalService bound to the current user, if configured."""
    service = getattr(request.app.state, "retrieval_service", None)
    return service.for_user(user_id) if service is not None else None


def get_optional_job_discovery_service(request: Request) -> Optional[JobDiscoveryService]:
    """Retrieve JobDiscoveryService if configured on app state."""
    return getattr(request.app.state, "job_discovery_service", None)


def get_career_agent(request: Request) -> CareerAgent:
    """Retrieve or create the CareerAgent instance from FastAPI app state."""
    agent = getattr(request.app.state, "career_agent", None)
    if agent is None:
        agent = CareerAgent()
        request.app.state.career_agent = agent
    return agent


@router.get("/tools")
def list_agent_tools(agent: CareerAgent = Depends(get_career_agent)) -> dict:
    """List the registered tools available to the Career Agent."""
    return {"tools": agent.registry.list_tools()}


@router.post("/chat", response_model=AgentChatResponse)
def agent_chat(
    payload: AgentChatRequest,
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
    retrieval_service: Optional[RetrievalService] = Depends(get_optional_retrieval_service),
    job_discovery_service: Optional[JobDiscoveryService] = Depends(
        get_optional_job_discovery_service
    ),
    agent: CareerAgent = Depends(get_career_agent),
):
    """Execute the tool-using Career Agent and return answer, steps, tools, and sources."""
    if not payload.message.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Message must not be empty.",
        )

    original_message = payload.message
    language = payload.language if payload.language in sarvam.LANGUAGES else None
    if language and not sarvam.needs_detection(original_message):
        # Written in English (e.g. dictated text deleted and English typed):
        # reply in English, whatever language was spoken before.
        language = None
    if language is None and sarvam.needs_detection(original_message) and sarvam.is_configured():
        # Typed in an Indian script: find out which language, to reply in it.
        try:
            language = sarvam.detect_language(original_message)
        except sarvam.SarvamError:
            language = None
    if language == "en-IN":
        language = None

    conversation = get_or_create_conversation(db, payload.conversation_id, original_message)
    # Jobs already shown in this chat, so asking for more brings new ones.
    payload = payload.model_copy(update={"exclude_job_urls": shown_job_urls(db, conversation)})
    if not payload.history:
        stored = recent_history(db, conversation)
        if stored:
            payload = payload.model_copy(update={"history": [ChatTurn(**turn) for turn in stored]})
    message_english: Optional[str] = None
    if language:
        try:
            message_english = sarvam.translate(payload.message, language, "en-IN")
        except sarvam.SarvamError as exc:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
        payload = payload.model_copy(update={"message": message_english})

    add_message(
        db, conversation, "user", original_message, content_english=message_english,
        payload={"attachment": payload.attachment_name} if payload.attachment_name else None,
    )

    result = agent.run(
        payload,
        db=db,
        ai_service=ai_service,
        retrieval_service=retrieval_service,
        job_discovery_service=job_discovery_service,
    )
    # Plain text only: the links are on the job cards, not in the reply.
    result.answer = plain_reply(result.answer)

    if language and result.answer:
        result.language = language
        result.message_english = message_english
        result.answer_english = result.answer
        try:
            result.answer = sarvam.translate(result.answer, "en-IN", language)
        except sarvam.SarvamError as exc:
            # Keep the English answer rather than failing the whole request.
            result.translation_error = str(exc)

    result.conversation_id = conversation.id
    add_message(
        db,
        conversation,
        "assistant",
        result.answer,
        content_english=result.answer_english,
        payload={
            "job_results": result.job_results.model_dump() if result.job_results else None,
            "language": result.language,
            "translation_error": result.translation_error,
            "success": result.success,
            "status": result.status,
            "resume_filename_used": result.resume_filename_used,
            "resume_id_used": result.resume_id_used,
        },
    )

    if not result.success and result.status == "provider_unavailable":
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=result.model_dump(),
        )
    if not result.success and result.status == "provider_error":
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content=result.model_dump(),
        )

    return result
