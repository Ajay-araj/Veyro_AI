"""Messages section (company replies, interview invites, support) and Contact & support."""

from datetime import datetime, timezone
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.database import get_db, session_user_id
from app.models import InboxMessage, User
from app.services import mailer
from app.services.demo_data import deliver_due_replies

router = APIRouter(tags=["messages"])


class MessageRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    application_id: Optional[int] = None
    direction: str
    kind: str
    sender_name: Optional[str] = None
    sender_email: Optional[str] = None
    recipient_email: Optional[str] = None
    subject: str
    body: str
    is_demo: bool
    is_read: bool
    emailed: bool
    created_at: datetime


class SentMessage(BaseModel):
    """An email the user sent from Veyro (e.g. to an interviewer), kept in Messages."""

    application_id: Optional[int] = None
    recipient_email: str = Field(..., max_length=255)
    subject: str = Field(..., min_length=1, max_length=500)
    body: str = Field(..., min_length=1, max_length=20000)
    is_demo: bool = False


class SupportRequest(BaseModel):
    category: Literal["technical", "customer_service", "feedback"] = "technical"
    subject: str = Field(..., min_length=3, max_length=200)
    message: str = Field(..., min_length=10, max_length=5000)


_CATEGORY = {
    "technical": "Technical problem",
    "customer_service": "Customer service",
    "feedback": "Feedback",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


@router.get("/messages", response_model=List[MessageRecord])
def list_messages(db: Session = Depends(get_db)) -> List[MessageRecord]:
    """All messages, newest first. Demo replies that are due arrive here too."""
    deliver_due_replies(db)
    rows = db.query(InboxMessage).order_by(InboxMessage.created_at.desc(), InboxMessage.id.desc()).all()
    return [MessageRecord.model_validate(r) for r in rows]


@router.get("/messages/unread-count")
def unread_count(db: Session = Depends(get_db)) -> dict:
    deliver_due_replies(db)
    count = (
        db.query(InboxMessage)
        .filter(InboxMessage.direction == "in", InboxMessage.is_read.is_(False))
        .count()
    )
    return {"unread": count}


@router.post("/messages/{message_id}/read", response_model=MessageRecord)
def mark_read(message_id: int, db: Session = Depends(get_db)) -> MessageRecord:
    row = db.query(InboxMessage).filter(InboxMessage.id == message_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found.")
    row.is_read = True
    db.commit()
    db.refresh(row)
    return MessageRecord.model_validate(row)


@router.post("/messages/sent", response_model=MessageRecord)
def record_sent(payload: SentMessage, db: Session = Depends(get_db)) -> MessageRecord:
    """Keep a copy of an email the user wrote from Veyro (sent from their own Gmail)."""
    user = db.get(User, session_user_id(db))
    row = InboxMessage(
        application_id=payload.application_id,
        direction="out",
        kind="sent",
        sender_name="You",
        sender_email=user.email if user else None,
        recipient_email=payload.recipient_email.strip(),
        subject=payload.subject.strip(),
        body=payload.body,
        is_demo=payload.is_demo,
        is_read=True,
        created_at=_now(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return MessageRecord.model_validate(row)


@router.get("/support")
def support_info() -> dict:
    """The contact address shown in the app, and whether the form can send email."""
    return {"email": mailer.support_email() or None, "can_send": mailer.is_configured()}


@router.post("/support", response_model=MessageRecord)
def contact_support(payload: SupportRequest, db: Session = Depends(get_db)) -> MessageRecord:
    """Email a support request to Veyro's inbox; replies go to the user's own email."""
    to = mailer.support_email()
    if not to:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Support email isn't set up.")
    user = db.get(User, session_user_id(db))
    who = (user.name or user.email) if user else "A Veyro user"
    category = _CATEGORY[payload.category]
    subject = f"[Veyro {category}] {payload.subject.strip()}"
    body = (
        f"{category} from {who}" + (f" <{user.email}>" if user and user.email else "") + "\n\n"
        f"{payload.message.strip()}\n\n-- Sent from the Contact & support form in Veyro AI."
    )
    emailed = mailer.send_email(to, subject, body, reply_to=user.email if user and user.email else None)
    if not emailed and mailer.is_configured():
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Couldn't send right now. Please email {to} directly.",
        )
    now = _now()
    sent = InboxMessage(
        direction="out", kind="support", sender_name="You",
        sender_email=user.email if user else None, recipient_email=to,
        subject=subject, body=payload.message.strip(), is_read=True, emailed=emailed, created_at=now,
    )
    ack = InboxMessage(
        direction="in", kind="support", sender_name="Veyro support", sender_email=to,
        recipient_email=user.email if user else None,
        subject=f"We received your message: {payload.subject.strip()}",
        body=(
            f"Thanks for contacting Veyro support about \"{payload.subject.strip()}\". "
            + (
                f"We received it and will work to resolve your problem soon. We'll reply to your email address."
                if emailed
                else f"Email sending isn't set up on this server yet, so please also email {to} directly."
            )
        ),
        created_at=now,
    )
    # Also email the person, from Veyro's Gmail, so they know it arrived.
    if user and user.email:
        first_name = (user.name or "").split(" ")[0] or "there"
        body = "\n\n".join([
            f"Hi {first_name},",
            f"Thanks for contacting Veyro support. We received your message about "
            f"\"{payload.subject.strip()}\" and we will work to resolve your problem soon. "
            "We'll reply to this email address.",
            f"Your message:\n{payload.message.strip()}",
            "-- Veyro support",
        ])
        ack.emailed = mailer.send_email(
            user.email, ack.subject, body, from_name="Veyro support", reply_to=to
        )
    db.add_all([sent, ack])
    db.commit()
    db.refresh(sent)
    return MessageRecord.model_validate(sent)
