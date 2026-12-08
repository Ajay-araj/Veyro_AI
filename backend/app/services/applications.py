"""Apply assistant: draft application text for a job and track applications.

Veyro does not submit applications to job sites. It drafts a cover letter
and a short pitch from the stored resume, the user copies them, opens the
listing's own apply page, and the application is recorded here.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.models import JobApplication
from app.services.career_tools_common import (
    ensure_string_list,
    generate_structured_json,
    optional_clean_str,
    untrusted,
)
from app.services.demo_data import deliver_due_replies, is_demo_url, schedule_reply
from app.services.job_schemas import NormalizedJobListing

ApplicationStatus = Literal["saved", "applied", "interview", "offer", "accepted", "rejected"]

_DRAFT_SYSTEM_PROMPT = """\
You prepare a complete job application kit for a candidate, using only facts from their \
resume. Never invent employers, degrees, projects, numbers, dates or skills the resume does \
not show; if the job wants something the resume lacks, leave it out rather than claim it. \
Write plainly and specifically; no cliches such as 'I am writing to express'.
Return JSON only, in this shape:
{
  "tailored_resume": "the resume rewritten for this job in Markdown: a 2-line summary aimed at the role, a Skills line with the job's matching skills first, then Experience and Projects with bullets reordered and reworded to stress what this job asks for. Same facts only.",
  "cover_letter": "3 short paragraphs, under 220 words, addressed to the hiring team",
  "answers": [{"question": "common application question", "answer": "2-4 sentences"}],
  "recruiter_message": "a LinkedIn message to the recruiter, under 300 characters",
  "short_pitch": "2-3 sentences for a 'Why are you a good fit?' box",
  "key_points": ["3-5 resume facts most relevant to this job"]
}
For answers, cover: why this role, a relevant project, and your strongest matching skill. \
Add a question the job text itself asks, if any.
"""


class ApplicationAnswer(BaseModel):
    question: str
    answer: str


class ApplicationDraftRequest(BaseModel):
    job_id: int
    resume_id: Optional[int] = None


class ApplicationDraftResponse(BaseModel):
    job: NormalizedJobListing
    resume_id: Optional[int] = None
    cover_letter: str
    short_pitch: str
    key_points: List[str] = Field(default_factory=list)
    tailored_resume: str = ""
    answers: List[ApplicationAnswer] = Field(default_factory=list)
    recruiter_message: str = ""
    provider: Optional[str] = None
    model: Optional[str] = None


class ApplicationCreate(BaseModel):
    job_id: int
    status: ApplicationStatus = "applied"
    applied_via: Optional[Literal["email", "link"]] = None
    contact_email: Optional[str] = Field(default=None, max_length=255)
    cover_letter: Optional[str] = Field(default=None, max_length=20000)
    notes: Optional[str] = Field(default=None, max_length=5000)


class ApplicationUpdate(BaseModel):
    status: Optional[ApplicationStatus] = None
    notes: Optional[str] = Field(default=None, max_length=5000)


class ApplicationRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job_id: Optional[int] = None
    title: str
    company: Optional[str] = None
    location: Optional[str] = None
    source: Optional[str] = None
    source_url: str
    status: str
    cover_letter: Optional[str] = None
    notes: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    is_demo: bool = False
    applied_via: Optional[str] = None
    contact_email: Optional[str] = None
    reply_due_at: Optional[datetime] = None
    interview_at: Optional[datetime] = None
    interview_mode: Optional[str] = None
    interview_place: Optional[str] = None
    interviewer_name: Optional[str] = None
    interviewer_email: Optional[str] = None


def _job_text(job: NormalizedJobListing) -> str:
    parts = [f"Job title: {job.title}"]
    if job.company:
        parts.append(f"Company: {job.company}")
    if job.location:
        parts.append(f"Location: {job.location}")
    if job.required_skills:
        parts.append("Skills mentioned: " + ", ".join(job.required_skills[:15]))
    parts.append(job.description or "")
    return "\n".join(parts)


def draft_application(
    ai_service: Any,
    resume_text: str,
    job: NormalizedJobListing,
) -> ApplicationDraftResponse:
    """Write a cover letter, short pitch and key points for one job."""
    if not (resume_text or "").strip():
        raise ValueError("Upload a resume first, so the letter can be based on it.")
    prompt = (
        f"Candidate resume:\n{resume_text.strip()[:12000]}\n\n"
        f"Job listing:\n{untrusted(_job_text(job)[:6000])}\n\n"
        "Write the application text and return JSON only."
    )
    data, ai_response = generate_structured_json(
        ai_service, prompt=prompt, system_instruction=_DRAFT_SYSTEM_PROMPT
    )
    cover_letter = optional_clean_str(data.get("cover_letter"))
    if not cover_letter:
        raise ValueError("The AI did not return a cover letter. Try again.")
    answers = []
    for entry in data.get("answers") or []:
        if isinstance(entry, dict):
            q = optional_clean_str(entry.get("question"))
            a = optional_clean_str(entry.get("answer"))
            if q and a:
                answers.append(ApplicationAnswer(question=q, answer=a))
    return ApplicationDraftResponse(
        job=job,
        tailored_resume=optional_clean_str(data.get("tailored_resume")) or "",
        answers=answers[:5],
        recruiter_message=optional_clean_str(data.get("recruiter_message")) or "",
        cover_letter=cover_letter,
        short_pitch=optional_clean_str(data.get("short_pitch")) or "",
        key_points=ensure_string_list(data.get("key_points"))[:5],
        provider=ai_response.provider,
        model=ai_response.model,
    )


def record_application(
    db: Session,
    job: NormalizedJobListing,
    payload: ApplicationCreate,
) -> JobApplication:
    """Save the application, or update it if this listing was already saved."""
    now = datetime.now(timezone.utc)
    record = db.query(JobApplication).filter(JobApplication.source_url == job.source_url).first()
    if record is None:
        record = JobApplication(
            job_id=job.id,
            title=job.title,
            company=job.company,
            location=job.location,
            source=job.source_name,
            source_url=job.source_url,
            created_at=now,
        )
        db.add(record)
    record.status = payload.status
    record.is_demo = is_demo_url(job.source_url)
    if payload.applied_via is not None:
        record.applied_via = payload.applied_via
    if payload.contact_email is not None:
        record.contact_email = payload.contact_email.strip() or None
    schedule_reply(record)
    if payload.cover_letter is not None:
        record.cover_letter = payload.cover_letter
    if payload.notes is not None:
        record.notes = payload.notes
    record.updated_at = now
    db.commit()
    db.refresh(record)
    return record


def list_applications(db: Session, status: Optional[str] = None) -> List[JobApplication]:
    deliver_due_replies(db)  # demo companies "reply" when their time comes
    query = db.query(JobApplication)
    if status:
        query = query.filter(JobApplication.status == status)
    return query.order_by(JobApplication.updated_at.desc()).all()


def update_application(db: Session, app_id: int, payload: ApplicationUpdate) -> JobApplication:
    record = db.query(JobApplication).filter(JobApplication.id == app_id).first()
    if record is None:
        raise LookupError(f"Application {app_id} not found.")
    if payload.status is not None:
        record.status = payload.status
    if payload.notes is not None:
        record.notes = payload.notes
    record.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(record)
    return record
