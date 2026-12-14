"""Apply assistant routes: draft application text, and track applications."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.routers.tools import _execute_tool, get_ai_service
from app.services.ai_provider import AIService
from app.services.applications import (
    ApplicationCreate,
    ApplicationDraftRequest,
    ApplicationDraftResponse,
    ApplicationLetterResponse,
    ApplicationRecord,
    ApplicationUpdate,
    draft_application,
    list_applications,
    record_application,
    update_application,
    write_application_letter,
)
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from pydantic import BaseModel, Field

from app.database import session_user_id
from app.services import mailer
from app.services.career_tools_common import resolve_resume_input
from app.services.contact_finder import ContactSuggestion, find_contact
from app.services.job_discovery import JobDiscoveryService
from app.models import InboxMessage, Resume, User
from app.routers.resume import UPLOADS_DIR, resume_pdf_bytes


class SendApplicationRequest(BaseModel):
    job_id: int
    resume_id: Optional[int] = None
    to: str = Field(..., min_length=3, max_length=255)
    subject: str = Field(..., min_length=1, max_length=500)
    body: str = Field(..., min_length=1, max_length=20000)


class SendApplicationResponse(BaseModel):
    sent: bool
    attached: bool
    gmail_url: Optional[str] = None
    application_id: Optional[int] = None

router = APIRouter(prefix="/applications", tags=["applications"])


def _job_or_404(db: Session, job_id: int):
    job = JobDiscoveryService.get_job_by_id(db, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found. Search again; old listings are removed after a few weeks.",
        )
    return job


@router.post("/draft", response_model=ApplicationDraftResponse)
def draft(
    payload: ApplicationDraftRequest,
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
) -> ApplicationDraftResponse:
    """Write a cover letter and short pitch for one discovered job."""
    job = _job_or_404(db, payload.job_id)

    def _run() -> ApplicationDraftResponse:
        resume_id = payload.resume_id
        if resume_id is None:
            latest = db.query(Resume).order_by(Resume.id.desc()).first()
            if latest is None:
                raise ValueError("Upload a resume first, so the letter can be based on it.")
            resume_id = latest.id
        resolved_id, _, resume_text = resolve_resume_input(db, resume_id=resume_id)
        result = draft_application(ai_service, resume_text, job)
        result.resume_id = resolved_id
        return result

    return _execute_tool(_run)


@router.post("/letter", response_model=ApplicationLetterResponse)
def letter(
    payload: ApplicationDraftRequest,
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
) -> ApplicationLetterResponse:
    """Just the application email for one job (quick: one short AI call, or a plain letter)."""
    job = _job_or_404(db, payload.job_id)

    def _run() -> ApplicationLetterResponse:
        resume_id = payload.resume_id
        if resume_id is None:
            latest = db.query(Resume).order_by(Resume.id.desc()).first()
            if latest is None:
                raise ValueError("Upload a resume first, so the letter can be based on it.")
            resume_id = latest.id
        _, _, resume_text = resolve_resume_input(db, resume_id=resume_id)
        return write_application_letter(ai_service, resume_text, job)

    return _execute_tool(_run)


@router.get("/contact/{job_id}", response_model=ContactSuggestion)
def contact(job_id: int, db: Session = Depends(get_db)) -> ContactSuggestion:
    """The address to send this application to: from the listing or the company's website."""
    job = _job_or_404(db, job_id)
    if job.source_name == "demo":
        return ContactSuggestion(email=mailer.demo_company_email() or None, source="listing")
    company, description = job.company, job.description
    db.close()  # the lookup can take seconds: don't hold a database connection
    return find_contact(company, description)


@router.post("/send-email", response_model=SendApplicationResponse)
def send_email(payload: SendApplicationRequest, db: Session = Depends(get_db)) -> SendApplicationResponse:
    """Send the application from Veyro's Gmail with the resume PDF attached.

    Works for every user (no Gmail permission needed). The company's reply goes
    to the user (Reply-To), and the user gets a copy (Cc) in their own inbox.
    """
    job = _job_or_404(db, payload.job_id)
    if not mailer.is_configured():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Email sending isn't set up on this server.")
    user = db.get(User, session_user_id(db))
    user_email = user.email if user else None

    resume = None
    if payload.resume_id is not None:
        resume = db.query(Resume).filter(Resume.id == payload.resume_id).first()
    if resume is None:
        resume = db.query(Resume).order_by(Resume.id.desc()).first()
    pdf = resume_pdf_bytes(resume, UPLOADS_DIR)

    sender = (user.name if user and user.name else None) or (user_email.split("@")[0] if user_email else "A Veyro user")
    sent = mailer.send_email(
        payload.to.strip(),
        payload.subject.strip(),
        payload.body,
        from_name=f"{sender} via Veyro",
        reply_to=user_email,
        cc=user_email,
        attachment_bytes=pdf,
        attachment_name=resume.filename if (pdf and resume) else None,
    )
    if not sent:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="The email couldn't be sent right now. Try again in a minute.")

    record = record_application(
        db,
        job,
        ApplicationCreate(
            job_id=payload.job_id,
            status="applied",
            applied_via="email",
            contact_email=payload.to.strip(),
            cover_letter=payload.body,
        ),
    )
    db.add(
        InboxMessage(
            application_id=record.id,
            direction="out",
            kind="sent",
            sender_name="You",
            sender_email=user_email,
            recipient_email=payload.to.strip(),
            subject=payload.subject.strip(),
            body=payload.body,
            is_demo=bool(record.is_demo),
            is_read=True,
            emailed=True,
            created_at=datetime.now(timezone.utc),
        )
    )
    db.commit()
    # Opens the person's Gmail on their copy of the application.
    gmail_url = None
    if user_email:
        gmail_url = (
            f"https://mail.google.com/mail/?authuser={quote(user_email)}"
            f"#search/{quote('in:anywhere subject:(' + payload.subject.strip() + ')')}"
        )
    return SendApplicationResponse(sent=True, attached=pdf is not None, gmail_url=gmail_url, application_id=record.id)


@router.post("", response_model=ApplicationRecord)
def create(payload: ApplicationCreate, db: Session = Depends(get_db)) -> ApplicationRecord:
    """Record that the user applied to (or saved) a job."""
    job = _job_or_404(db, payload.job_id)
    return ApplicationRecord.model_validate(record_application(db, job, payload))


@router.get("", response_model=List[ApplicationRecord])
def list_all(status_filter: Optional[str] = None, db: Session = Depends(get_db)) -> List[ApplicationRecord]:
    """All tracked applications, most recently updated first."""
    return [ApplicationRecord.model_validate(r) for r in list_applications(db, status_filter)]


@router.patch("/{app_id}", response_model=ApplicationRecord)
def update(app_id: int, payload: ApplicationUpdate, db: Session = Depends(get_db)) -> ApplicationRecord:
    """Change an application's status or notes."""
    try:
        return ApplicationRecord.model_validate(update_application(db, app_id, payload))
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
