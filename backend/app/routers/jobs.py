"""FastAPI router for Phase 5 Job Discovery and Recommendations."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.database import get_db, get_current_user_id
from app.services.ai_provider import AIService
from app.services.job_discovery import JobDiscoveryService
from app.services.job_recommender import JobRecommender
from app.services.job_schemas import (
    JobRecommendationsRequest,
    JobRecommendationsResponse,
    JobSearchRequest,
    JobSearchResponse,
    NormalizedJobListing,
    SourceStatusInfo,
)
from app.services.retrieval_service import RetrievalService

router = APIRouter(prefix="/jobs", tags=["jobs"])


def get_job_discovery_service(request: Request) -> JobDiscoveryService:
    """Retrieve or create the shared JobDiscoveryService from app state."""
    svc = getattr(request.app.state, "job_discovery_service", None)
    if svc is None:
        svc = JobDiscoveryService()
        request.app.state.job_discovery_service = svc
    return svc


def get_optional_ai_service(request: Request) -> Optional[AIService]:
    """Retrieve AIService if configured on app state."""
    return getattr(request.app.state, "ai_service", None)


def get_optional_retrieval_service(
    request: Request, user_id: int = Depends(get_current_user_id)
) -> Optional[RetrievalService]:
    """The app's RetrievalService bound to the current user, if configured."""
    service = getattr(request.app.state, "retrieval_service", None)
    return service.for_user(user_id) if service is not None else None


@router.get("/sources", response_model=List[SourceStatusInfo])
def get_job_sources(
    discovery_service: JobDiscoveryService = Depends(get_job_discovery_service),
) -> List[SourceStatusInfo]:
    """List supported and restricted job sources with honest capability metadata."""
    return discovery_service.list_sources()


@router.post("/search", response_model=JobSearchResponse)
def search_jobs(
    payload: JobSearchRequest,
    db: Session = Depends(get_db),
    discovery_service: JobDiscoveryService = Depends(get_job_discovery_service),
) -> JobSearchResponse:
    """Search permitted job sources by resume, role, skills, and preferences."""
    try:
        response, _, _, _, _ = discovery_service.search_jobs(db, payload)
        return response
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/recommendations", response_model=JobRecommendationsResponse)
def recommend_jobs(
    payload: JobRecommendationsRequest,
    db: Session = Depends(get_db),
    discovery_service: JobDiscoveryService = Depends(get_job_discovery_service),
    ai_service: Optional[AIService] = Depends(get_optional_ai_service),
    retrieval_service: Optional[RetrievalService] = Depends(get_optional_retrieval_service),
) -> JobRecommendationsResponse:
    """Discover jobs and rank them against the candidate's resume and preferences."""
    recommender = JobRecommender(discovery_service=discovery_service)
    try:
        return recommender.recommend(
            db,
            payload,
            ai_service=ai_service,
            retrieval_service=retrieval_service,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/{job_id}", response_model=NormalizedJobListing)
def get_discovered_job(
    job_id: int,
    db: Session = Depends(get_db),
    discovery_service: JobDiscoveryService = Depends(get_job_discovery_service),
) -> NormalizedJobListing:
    """Retrieve a persisted discovered job listing by its SQLite ID."""
    job = discovery_service.get_job_by_id(db, job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Discovered job {job_id} not found.",
        )
    return job
