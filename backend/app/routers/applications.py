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
    ApplicationRecord,
    ApplicationUpdate,
    draft_application,
    list_applications,
    record_application,
    update_application,
)
from app.services.career_tools_common import resolve_resume_input
from app.services.job_discovery import JobDiscoveryService
from app.models import Resume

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
