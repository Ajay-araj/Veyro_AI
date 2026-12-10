"""Profile, settings status, and chat history routes."""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app import auth
from app.database import get_db, session_user_id
from app.models import User
from app.services import sarvam
from app.services.job_discovery import JobDiscoveryService
from app.services.workspace import (
    truncate_conversation,
    ConversationDetail,
    ConversationRename,
    ConversationSummary,
    ProfileData,
    conversation_detail,
    delete_conversation,
    get_profile,
    list_conversations,
    rename_conversation,
    update_profile,
)

router = APIRouter(tags=["workspace"])


@router.get("/me")
def read_me(db: Session = Depends(get_db)) -> dict:
    """The signed-in user, and whether sign-in is on."""
    user = db.get(User, session_user_id(db))
    return {
        "id": user.id if user else None,
        "email": user.email if user else None,
        "name": user.name if user else None,
        "auth_enabled": auth.auth_enabled(),
    }


@router.get("/profile", response_model=ProfileData)
def read_profile(db: Session = Depends(get_db)) -> ProfileData:
    return ProfileData.model_validate(get_profile(db))


@router.put("/profile", response_model=ProfileData)
def save_profile(payload: ProfileData, db: Session = Depends(get_db)) -> ProfileData:
    return ProfileData.model_validate(update_profile(db, payload))


@router.get("/settings/status")
def settings_status(request: Request) -> dict:
    """Which services are configured on the running backend (no key values)."""
    ai = getattr(request.app.state, "ai_service", None)
    ai_status = ai.get_status() if ai is not None else {}
    discovery = getattr(request.app.state, "job_discovery_service", None) or JobDiscoveryService()
    feeds = [
        {"name": s.display_name, "status": s.status, "message": s.message}
        for s in discovery.list_sources()
    ]
    return {
        "ai": ai_status,
        "job_feeds": feeds,
        "voice": {
            "configured": sarvam.is_configured(),
            "message": "Sarvam AI ready." if sarvam.is_configured() else "Add SARVAM_API_KEY to backend/.env and restart the backend.",
        },
    }


@router.get("/conversations", response_model=List[ConversationSummary])
def conversations(db: Session = Depends(get_db)) -> List[ConversationSummary]:
    return [ConversationSummary.model_validate(c) for c in list_conversations(db)]


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def conversation(conversation_id: int, db: Session = Depends(get_db)) -> ConversationDetail:
    try:
        return conversation_detail(db, conversation_id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.patch("/conversations/{conversation_id}", response_model=ConversationSummary)
def rename(conversation_id: int, payload: ConversationRename, db: Session = Depends(get_db)) -> ConversationSummary:
    try:
        return ConversationSummary.model_validate(rename_conversation(db, conversation_id, payload.title))
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/conversations/{conversation_id}/truncate")
def truncate(conversation_id: int, keep: int, db: Session = Depends(get_db)) -> dict:
    """Drop every message after the first `keep` (used when the person edits an earlier prompt)."""
    try:
        return {"removed": truncate_conversation(db, conversation_id, keep)}
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove(conversation_id: int, db: Session = Depends(get_db)) -> None:
    try:
        delete_conversation(db, conversation_id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
