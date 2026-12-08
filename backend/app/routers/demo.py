"""Demo data for presenting Veyro: sample jobs and applications, kept apart from real ones."""

from typing import List

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db, session_user_id
from app.services.demo_data import (
    REPLY_DELAY_SECONDS,
    clear_demo_applications,
    ensure_demo_jobs,
    seed_demo_applications,
)
from app.services.job_discovery import _record_to_schema
from app.services.job_schemas import NormalizedJobListing

router = APIRouter(prefix="/demo", tags=["demo"])


@router.get("/jobs", response_model=List[NormalizedJobListing])
def demo_jobs(db: Session = Depends(get_db)) -> List[NormalizedJobListing]:
    """The demo job listings (their source is "demo")."""
    return [_record_to_schema(row) for row in ensure_demo_jobs(db)]


@router.post("/seed")
def seed(db: Session = Depends(get_db)) -> dict:
    """Add sample applications at every stage (accepted, rejected, interview, waiting)."""
    added = seed_demo_applications(db, session_user_id(db))
    return {"added": added, "reply_delay_seconds": REPLY_DELAY_SECONDS}


@router.delete("")
def clear(db: Session = Depends(get_db)) -> dict:
    """Remove this user's demo applications. Real applications are not touched."""
    return {"removed": clear_demo_applications(db)}
