"""Local user profile and saved chat conversations."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.models import Conversation, ConversationMessage, UserProfile


# ------------------------------------------------------------------ profile ---

class ProfileData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: Optional[str] = Field(default=None, max_length=120)
    target_role: Optional[str] = Field(default=None, max_length=255)
    location: Optional[str] = Field(default=None, max_length=255)
    work_mode: Optional[str] = Field(default=None, max_length=50)
    experience_level: Optional[str] = Field(default=None, max_length=100)
    expected_monthly_salary: Optional[int] = Field(default=None, ge=0)
    default_resume_id: Optional[int] = None


def get_profile(db: Session) -> UserProfile:
    """The single profile row, created empty on first use."""
    profile = db.query(UserProfile).order_by(UserProfile.id).first()
    if profile is None:
        profile = UserProfile(updated_at=datetime.now(timezone.utc))
        db.add(profile)
        db.commit()
        db.refresh(profile)
    return profile


def update_profile(db: Session, data: ProfileData) -> UserProfile:
    profile = get_profile(db)
    for key, value in data.model_dump().items():
        if isinstance(value, str):
            value = value.strip() or None
        setattr(profile, key, value)
    profile.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(profile)
    return profile


# ------------------------------------------------------------ conversations ---

class ConversationSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    created_at: datetime
    updated_at: datetime


class StoredMessage(BaseModel):
    id: int
    role: str
    content: str
    content_english: Optional[str] = None
    payload: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ConversationDetail(ConversationSummary):
    messages: List[StoredMessage] = Field(default_factory=list)


class ConversationRename(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)


def _title_from(message: str) -> str:
    text = " ".join(message.split())
    return (text[:57] + "...") if len(text) > 60 else (text or "New chat")


def list_conversations(db: Session, limit: int = 100) -> List[Conversation]:
    return db.query(Conversation).order_by(Conversation.updated_at.desc()).limit(limit).all()


def get_or_create_conversation(db: Session, conversation_id: Optional[int], first_message: str) -> Conversation:
    if conversation_id is not None:
        conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if conv is not None:
            return conv
    now = datetime.now(timezone.utc)
    conv = Conversation(title=_title_from(first_message), created_at=now, updated_at=now)
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


def add_message(
    db: Session,
    conv: Conversation,
    role: str,
    content: str,
    *,
    content_english: Optional[str] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> None:
    now = datetime.now(timezone.utc)
    db.add(
        ConversationMessage(
            conversation_id=conv.id,
            role=role,
            content=content,
            content_english=content_english,
            payload_json=json.dumps(payload, default=str) if payload else None,
            created_at=now,
        )
    )
    conv.updated_at = now
    db.commit()


def recent_history(db: Session, conv: Conversation, limit: int = 6) -> List[Dict[str, str]]:
    """The last few turns, oldest first, in English (the language the agent works in)."""
    rows = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.conversation_id == conv.id)
        .order_by(ConversationMessage.id.desc())
        .limit(limit)
        .all()
    )
    return [
        {"role": r.role, "content": (r.content_english or r.content)[:4000]}
        for r in reversed(rows)
        if r.role in ("user", "assistant")
    ]


def conversation_detail(db: Session, conversation_id: int) -> ConversationDetail:
    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if conv is None:
        raise LookupError(f"Conversation {conversation_id} not found.")
    rows = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.conversation_id == conv.id)
        .order_by(ConversationMessage.id)
        .all()
    )
    messages = []
    for r in rows:
        try:
            payload = json.loads(r.payload_json) if r.payload_json else {}
        except ValueError:
            payload = {}
        messages.append(
            StoredMessage(
                id=r.id,
                role=r.role,
                content=r.content,
                content_english=r.content_english,
                payload=payload,
                created_at=r.created_at,
            )
        )
    return ConversationDetail(
        id=conv.id, title=conv.title, created_at=conv.created_at, updated_at=conv.updated_at, messages=messages
    )


def rename_conversation(db: Session, conversation_id: int, title: str) -> Conversation:
    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if conv is None:
        raise LookupError(f"Conversation {conversation_id} not found.")
    conv.title = title.strip()
    db.commit()
    db.refresh(conv)
    return conv


def shown_job_urls(db: Session, conv: Conversation) -> List[str]:
    """Links of the real jobs already shown in this chat's replies."""
    urls: List[str] = []
    rows = (
        db.query(ConversationMessage.payload_json)
        .filter(ConversationMessage.conversation_id == conv.id, ConversationMessage.role == "assistant")
        .all()
    )
    for (payload_json,) in rows:
        try:
            results = (json.loads(payload_json) if payload_json else {}).get("job_results") or {}
        except ValueError:
            continue
        for key in ("recommendations", "more_jobs"):
            for rec in results.get(key) or []:
                url = ((rec or {}).get("job") or {}).get("source_url")
                if url:
                    urls.append(url)
    return urls


def truncate_conversation(db: Session, conversation_id: int, keep: int) -> int:
    """Keep the first `keep` messages and delete the rest (an earlier prompt was edited)."""
    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if conv is None:
        raise LookupError(f"Conversation {conversation_id} not found.")
    rows = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.conversation_id == conv.id)
        .order_by(ConversationMessage.id)
        .all()
    )
    removed = 0
    for row in rows[max(0, keep):]:
        db.delete(row)
        removed += 1
    db.commit()
    return removed


def delete_conversation(db: Session, conversation_id: int) -> None:
    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if conv is None:
        raise LookupError(f"Conversation {conversation_id} not found.")
    # SQLite foreign keys are off, so delete the messages explicitly.
    db.query(ConversationMessage).filter(ConversationMessage.conversation_id == conv.id).delete()
    db.delete(conv)
    db.commit()
