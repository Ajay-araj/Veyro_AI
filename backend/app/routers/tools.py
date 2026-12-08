"""FastAPI router for Phase 3 modular Career AI tools."""

from typing import Callable, Optional, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.database import get_db, get_current_user_id
from app.schemas import (
    CareerRoadmapRequest,
    CareerRoadmapResponse,
    InterviewPrepRequest,
    InterviewPrepResponse,
    JobAnalysisRequest,
    JobAnalysisResponse,
    JobMatchRequest,
    JobMatchResponse,
    SkillGapRequest,
    SkillGapResponse,
    StructuredResumeAnalysisRequest,
    StructuredResumeAnalysisResponse,
)
from app.services.ai_provider import (
    AIService,
    AllProvidersFailedError,
    NonRecoverableAIError,
)
from app.services.career_tools_common import (
    ToolOutputError,
    fetch_memory_context,
    resolve_job_description_input,
    resolve_resume_input,
)
from app.services.interview_prep import generate_interview_prep
from app.services.job_analyzer import analyze_job_description
from app.services.job_matcher import match_resume_to_job
from app.services.resume_analyzer import analyze_resume_structured
from app.services.retrieval_service import RetrievalService
from app.services.roadmap_generator import generate_career_roadmap
from app.services.skill_gap_analyzer import analyze_skill_gaps

router = APIRouter(prefix="/tools", tags=["career-tools"])

T = TypeVar("T")


def get_ai_service(request: Request) -> AIService:
    """Retrieve the shared AIService from FastAPI app state."""
    return request.app.state.ai_service


def get_optional_retrieval_service(
    request: Request, user_id: int = Depends(get_current_user_id)
) -> Optional[RetrievalService]:
    """The app's RetrievalService bound to the current user, if configured."""
    service = getattr(request.app.state, "retrieval_service", None)
    return service.for_user(user_id) if service is not None else None


def _execute_tool(fn: Callable[[], T]) -> T:
    """Run a career tool callable and map domain/AI errors to clean HTTP responses."""
    try:
        return fn()
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except ToolOutputError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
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


@router.post("/resume-analysis", response_model=StructuredResumeAnalysisResponse)
def run_resume_analysis(
    payload: StructuredResumeAnalysisRequest,
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
) -> StructuredResumeAnalysisResponse:
    """Tool 1: Extract grounded skills, education, experience, projects, and feedback."""

    def _run() -> StructuredResumeAnalysisResponse:
        resume_id, filename, resume_text = resolve_resume_input(
            db,
            resume_id=payload.resume_id,
            resume_text=payload.resume_text,
        )
        return analyze_resume_structured(
            ai_service,
            resume_text,
            resume_id=resume_id,
            filename=filename,
        )

    return _execute_tool(_run)


@router.post("/job-analysis", response_model=JobAnalysisResponse)
def run_job_analysis(
    payload: JobAnalysisRequest,
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
) -> JobAnalysisResponse:
    """Tool 2: Extract structured requirements, skills, and keywords from a job description."""

    def _run() -> JobAnalysisResponse:
        jd_id, _, jd_text = resolve_job_description_input(
            db,
            job_description_id=payload.job_description_id,
            job_description=payload.job_description,
        )
        return analyze_job_description(
            ai_service,
            jd_text,
            job_description_id=jd_id,
        )

    return _execute_tool(_run)


@router.post("/job-match", response_model=JobMatchResponse)
def run_job_match(
    payload: JobMatchRequest,
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
    retrieval_service: Optional[RetrievalService] = Depends(get_optional_retrieval_service),
) -> JobMatchResponse:
    """Tool 3: Compare a resume against a job description with transparent scoring."""

    def _run() -> JobMatchResponse:
        resume_id, filename, resume_text = resolve_resume_input(
            db,
            resume_id=payload.resume_id,
            resume_text=payload.resume_text,
        )
        jd_id, jd_title, jd_text = resolve_job_description_input(
            db,
            job_description_id=payload.job_description_id,
            job_description=payload.job_description,
        )
        return match_resume_to_job(
            ai_service,
            resume_text,
            jd_text,
            resume_id=resume_id,
            filename=filename,
            job_description_id=jd_id,
            job_title_hint=jd_title,
            retrieval_service=retrieval_service,
            use_rag=payload.use_rag,
        )

    return _execute_tool(_run)


@router.post("/skill-gap", response_model=SkillGapResponse)
def run_skill_gap_analysis(
    payload: SkillGapRequest,
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
    retrieval_service: Optional[RetrievalService] = Depends(get_optional_retrieval_service),
) -> SkillGapResponse:
    """Tool 4: Identify prioritized skill gaps for a target role."""

    def _run() -> SkillGapResponse:
        resume_id, filename, resume_text = resolve_resume_input(
            db,
            resume_id=payload.resume_id,
            resume_text=payload.resume_text,
        )
        jd_text = None
        if payload.job_description_id is not None or (
            payload.job_description and payload.job_description.strip()
        ):
            _, _, jd_text = resolve_job_description_input(
                db,
                job_description_id=payload.job_description_id,
                job_description=payload.job_description,
            )
        memories = fetch_memory_context(db)
        return analyze_skill_gaps(
            ai_service,
            resume_text,
            payload.target_role,
            resume_id=resume_id,
            filename=filename,
            job_description_text=jd_text,
            memories=memories,
            retrieval_service=retrieval_service,
            use_rag=payload.use_rag,
        )

    return _execute_tool(_run)


@router.post("/career-roadmap", response_model=CareerRoadmapResponse)
def run_career_roadmap(
    payload: CareerRoadmapRequest,
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
    retrieval_service: Optional[RetrievalService] = Depends(get_optional_retrieval_service),
) -> CareerRoadmapResponse:
    """Tool 5: Generate a practical phased learning roadmap."""

    def _run() -> CareerRoadmapResponse:
        resume_id, filename, resume_text = resolve_resume_input(
            db,
            resume_id=payload.resume_id,
            resume_text=payload.resume_text,
        )
        jd_text = None
        if payload.job_description_id is not None or (
            payload.job_description and payload.job_description.strip()
        ):
            _, _, jd_text = resolve_job_description_input(
                db,
                job_description_id=payload.job_description_id,
                job_description=payload.job_description,
            )
        memories = fetch_memory_context(db)
        return generate_career_roadmap(
            ai_service,
            resume_text,
            payload.target_role,
            resume_id=resume_id,
            filename=filename,
            job_description_text=jd_text,
            skill_gaps=payload.skill_gaps,
            timeline_weeks=payload.timeline_weeks,
            memories=memories,
            retrieval_service=retrieval_service,
            use_rag=payload.use_rag,
        )

    return _execute_tool(_run)


@router.post("/interview-prep", response_model=InterviewPrepResponse)
def run_interview_prep(
    payload: InterviewPrepRequest,
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
    retrieval_service: Optional[RetrievalService] = Depends(get_optional_retrieval_service),
) -> InterviewPrepResponse:
    """Tool 6: Generate grounded interview preparation questions and guidance."""

    def _run() -> InterviewPrepResponse:
        resume_id, filename, resume_text = resolve_resume_input(
            db,
            resume_id=payload.resume_id,
            resume_text=payload.resume_text,
        )
        jd_id, jd_title, jd_text = resolve_job_description_input(
            db,
            job_description_id=payload.job_description_id,
            job_description=payload.job_description,
        )
        return generate_interview_prep(
            ai_service,
            resume_text,
            jd_text,
            resume_id=resume_id,
            filename=filename,
            job_description_id=jd_id,
            job_title_hint=jd_title,
            retrieval_service=retrieval_service,
            use_rag=payload.use_rag,
        )

    return _execute_tool(_run)
