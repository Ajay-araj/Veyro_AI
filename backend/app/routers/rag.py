"""RAG indexing, retrieval, job descriptions, and learning resources router."""

from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.database import get_current_user_id, get_db
from app.models import JobDescription, LearningResource
from app.schemas import (
    JobDescriptionCreate,
    JobDescriptionResponse,
    LearningResourceCreate,
    LearningResourceResponse,
    RAGBatchIndexResponse,
    RAGDeleteResponse,
    RAGSearchHit,
    RAGSearchRequest,
    RAGSearchResponse,
)
from app.services.embedding_service import EmbeddingError
from app.services.rag_service import RAGService, VALID_SOURCE_TYPES
from app.services.retrieval_service import RetrievalService

router = APIRouter(prefix="/rag", tags=["rag"])


def _iso(value: datetime) -> str:
    """Format a stored UTC datetime for the API, which returns ISO strings."""
    return value.isoformat()


def get_rag_service(request: Request) -> RAGService:
    """Retrieve the shared RAGService from FastAPI app state."""
    return request.app.state.rag_service


def get_retrieval_service(
    request: Request, user_id: int = Depends(get_current_user_id)
) -> RetrievalService:
    """The app's RetrievalService bound to the current user."""
    return request.app.state.retrieval_service.for_user(user_id)


@router.post("/index/resumes", response_model=RAGBatchIndexResponse)
def index_resumes(
    force: bool = Query(default=False),
    db: Session = Depends(get_db),
    rag_service: RAGService = Depends(get_rag_service),
) -> RAGBatchIndexResponse:
    """Index all uploaded resumes stored in SQLite into the vector database."""
    try:
        summary = rag_service.index_all_resumes(db, force=force)
        return RAGBatchIndexResponse(**summary)
    except EmbeddingError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc


@router.post("/index/memories", response_model=RAGBatchIndexResponse)
def index_memories(
    force: bool = Query(default=False),
    db: Session = Depends(get_db),
    rag_service: RAGService = Depends(get_rag_service),
) -> RAGBatchIndexResponse:
    """Index all saved user memories into the vector database."""
    try:
        summary = rag_service.index_all_memories(db, force=force)
        return RAGBatchIndexResponse(**summary)
    except EmbeddingError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc


@router.post("/jobs", response_model=JobDescriptionResponse, status_code=status.HTTP_201_CREATED)
def create_and_index_job(
    payload: JobDescriptionCreate,
    db: Session = Depends(get_db),
    rag_service: RAGService = Depends(get_rag_service),
) -> JobDescriptionResponse:
    """Save a job description in SQLite and index it into the vector database."""
    title = payload.title.strip()
    description = payload.description.strip()
    company = payload.company.strip() if payload.company else None
    if not title or not description:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Both job title and description are required.",
        )

    record = JobDescription(
        title=title,
        company=company or None,
        description=description,
        created_at=datetime.now(timezone.utc),
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    try:
        index_res = rag_service.index_job_description(record)
    except EmbeddingError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    return JobDescriptionResponse(
        id=record.id,
        title=record.title,
        company=record.company,
        description=record.description,
        created_at=_iso(record.created_at),
        index_status=index_res.get("status"),
        chunks_indexed=index_res.get("chunks_indexed", 0),
    )


@router.get("/jobs", response_model=List[JobDescriptionResponse])
def list_jobs(db: Session = Depends(get_db)) -> List[JobDescriptionResponse]:
    """Return saved job descriptions ordered by newest first."""
    records = db.query(JobDescription).order_by(JobDescription.id.desc()).all()
    return [
        JobDescriptionResponse(
            id=item.id,
            title=item.title,
            company=item.company,
            description=item.description,
            created_at=_iso(item.created_at),
        )
        for item in records
    ]


@router.post(
    "/resources",
    response_model=LearningResourceResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_and_index_resource(
    payload: LearningResourceCreate,
    db: Session = Depends(get_db),
    rag_service: RAGService = Depends(get_rag_service),
) -> LearningResourceResponse:
    """Save a manually supplied career learning resource and index it for retrieval."""
    title = payload.title.strip()
    filename = payload.filename.strip()
    content = payload.content.strip()
    source_info = payload.source_info.strip() if payload.source_info else None
    if not title or not filename or not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Title, filename, and content are required.",
        )

    record = LearningResource(
        title=title,
        filename=filename,
        source_info=source_info or None,
        content=content,
        created_at=datetime.now(timezone.utc),
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    try:
        index_res = rag_service.index_learning_resource(record)
    except EmbeddingError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    return LearningResourceResponse(
        id=record.id,
        title=record.title,
        filename=record.filename,
        source_info=record.source_info,
        created_at=_iso(record.created_at),
        index_status=index_res.get("status"),
        chunks_indexed=index_res.get("chunks_indexed", 0),
    )


@router.get("/resources", response_model=List[LearningResourceResponse])
def list_resources(db: Session = Depends(get_db)) -> List[LearningResourceResponse]:
    """Return saved career learning resources ordered by newest first."""
    records = db.query(LearningResource).order_by(LearningResource.id.desc()).all()
    return [
        LearningResourceResponse(
            id=item.id,
            title=item.title,
            filename=item.filename,
            source_info=item.source_info,
            created_at=_iso(item.created_at),
        )
        for item in records
    ]


@router.get("/index-status")
def get_index_status(
    db: Session = Depends(get_db),
    rag_service: RAGService = Depends(get_rag_service),
) -> dict:
    """Return SQLite document counts and persistent vector store indexing statistics."""
    return rag_service.get_index_status(db)


@router.post("/search", response_model=RAGSearchResponse)
def search_rag(
    payload: RAGSearchRequest,
    retrieval_service: RetrievalService = Depends(get_retrieval_service),
) -> RAGSearchResponse:
    """Search indexed documents using semantic similarity and metadata filters."""
    query = payload.query.strip()
    if not query:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Search query must not be empty.",
        )

    if payload.source_types:
        invalid = [s for s in payload.source_types if s not in VALID_SOURCE_TYPES]
        if invalid:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported source_types: {', '.join(invalid)}",
            )

    try:
        hits = retrieval_service.search(
            query,
            top_k=payload.top_k,
            min_relevance=payload.min_relevance,
            source_types=payload.source_types,
            source_id=payload.source_id,
        )
    except EmbeddingError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    return RAGSearchResponse(
        query=query,
        total_hits=len(hits),
        results=[
            RAGSearchHit(
                text=hit.text,
                source_type=hit.source_type,
                source_id=hit.source_id,
                filename=hit.filename,
                title=hit.title,
                page_number=hit.page_number,
                chunk_index=hit.chunk_index,
                relevance_score=hit.relevance_score,
            )
            for hit in hits
        ],
    )


@router.delete("/index/{source_type}/{source_id}", response_model=RAGDeleteResponse)
def delete_indexed_source(
    source_type: str,
    source_id: int,
    rag_service: RAGService = Depends(get_rag_service),
    user_id: int = Depends(get_current_user_id),
) -> RAGDeleteResponse:
    """Delete indexed vector chunks for a given source_type and source_id."""
    if source_type not in VALID_SOURCE_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported source_type '{source_type}'. Expected one of: {', '.join(VALID_SOURCE_TYPES)}.",
        )

    deleted_chunks = rag_service.delete_source(source_type, source_id, user_id=user_id)
    return RAGDeleteResponse(
        source_type=source_type,
        source_id=source_id,
        deleted_chunks=deleted_chunks,
        message=(
            f"Deleted {deleted_chunks} indexed chunk(s)."
            if deleted_chunks > 0
            else "No indexed chunks found for this source."
        ),
    )
