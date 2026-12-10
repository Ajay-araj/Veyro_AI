"""Resume upload, listing, and AI analysis router for VEYRO AI."""

import logging
import os
from pathlib import Path
from typing import List, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.responses import Response
from urllib.parse import quote
from sqlalchemy.orm import Session

from app.database import BASE_DIR, get_db
from app.models import Resume
from app.schemas import (
    ResumeAnalysisResponse,
    ResumeDeleteResponse,
    ResumeSummary,
    ResumeUploadResponse,
)
from app.services.ai_provider import (
    AIService,
    AllProvidersFailedError,
    NonRecoverableAIError,
)
from app.services.resume_analyzer import analyze_resume_with_meta
from app.services.rag_service import RAGService
from app.services.resume_parser import count_pdf_pages, extract_text_from_pdf

logger = logging.getLogger("veyro.resume")

router = APIRouter(tags=["resume"])

UPLOADS_DIR = BASE_DIR / "uploads"
MAX_RESUME_BYTES = int(os.getenv("MAX_RESUME_MB", "5")) * 1024 * 1024
MAX_RESUME_PAGES = int(os.getenv("MAX_RESUME_PAGES", "10"))


def get_optional_rag_service(request: Request) -> Optional[RAGService]:
    """Retrieve RAGService if configured on app state."""
    return getattr(request.app.state, "rag_service", None)


def get_ai_service_from_request(request: Request) -> AIService:
    """Retrieve the shared AIService from FastAPI application state."""
    return request.app.state.ai_service


@router.post("/upload-resume", response_model=ResumeUploadResponse)
def upload_resume(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    rag_service: Optional[RAGService] = Depends(get_optional_rag_service),
) -> ResumeUploadResponse:
    """Upload a PDF resume, extract its text, and persist it in SQLite."""
    original_name = Path(file.filename or "").name
    if not original_name or not original_name.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PDF files are supported.",
        )

    # Read one byte past the limit so an oversized file is detected without
    # loading all of it into memory.
    content = file.file.read(MAX_RESUME_BYTES + 1)
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded PDF file is empty.",
        )
    if len(content) > MAX_RESUME_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Resume PDF must be {MAX_RESUME_BYTES // (1024 * 1024)} MB or smaller.",
        )
    if not content.startswith(b"%PDF"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The uploaded file is not a valid PDF.",
        )

    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    # Every upload gets its own file name so two resumes never share a file,
    # and the database records exactly which file belongs to which row.
    target_path = UPLOADS_DIR / f"{Path(original_name).stem}_{uuid4().hex}.pdf"

    target_path.write_bytes(content)

    try:
        page_count = count_pdf_pages(target_path)
        extracted_text = (
            extract_text_from_pdf(target_path) if page_count <= MAX_RESUME_PAGES else ""
        )
    except Exception as exc:
        if target_path.exists():
            target_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to parse the uploaded PDF file.",
        ) from exc

    if page_count > MAX_RESUME_PAGES:
        target_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Resume PDF must have {MAX_RESUME_PAGES} pages or fewer.",
        )

    if not extracted_text:
        target_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "No readable text found in the uploaded PDF. If it is a scanned image, "
                "export it from your editor as a text PDF and upload that instead."
            ),
        )

    record = Resume(
        filename=original_name,
        stored_filename=target_path.name,
        extracted_text=extracted_text,
        file_data=content,
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    # Index right away so chat can use the resume without a manual
    # "Index resumes" step. A failure here doesn't fail the upload.
    indexed = False
    if rag_service is not None:
        try:
            rag_service.index_resume(record)
            indexed = True
        except Exception as exc:
            logger.warning(
                "Uploaded resume_id=%s was not indexed (%s).", record.id, type(exc).__name__
            )

    return ResumeUploadResponse(
        id=record.id,
        filename=record.filename,
        extracted_text=record.extracted_text,
        text_length=len(record.extracted_text),
        indexed=indexed,
    )


@router.delete("/resumes/{resume_id}", response_model=ResumeDeleteResponse)
def delete_resume(
    resume_id: int,
    db: Session = Depends(get_db),
    rag_service: Optional[RAGService] = Depends(get_optional_rag_service),
) -> ResumeDeleteResponse:
    """Delete a resume: its database row, its indexed chunks and its uploaded file."""
    record = db.query(Resume).filter(Resume.id == resume_id).first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Resume {resume_id} not found.",
        )

    deleted_chunks = 0
    if rag_service is not None:
        deleted_chunks = rag_service.delete_source("resume", resume_id, user_id=record.user_id)

    # Only delete the file this row owns. Rows from before stored_filename
    # existed may share a name with a newer upload, so their file is left.
    file_deleted = False
    if record.stored_filename:
        path = UPLOADS_DIR / Path(record.stored_filename).name
        if path.exists():
            path.unlink()
            file_deleted = True

    db.delete(record)
    db.commit()
    return ResumeDeleteResponse(
        deleted_id=resume_id,
        deleted_chunks=deleted_chunks,
        file_deleted=file_deleted,
    )


def resume_pdf_bytes(record: Optional[Resume], uploads_dir: Path = UPLOADS_DIR) -> Optional[bytes]:
    """The resume's original PDF: from the database, or from uploads/ for older rows."""
    if record is None:
        return None
    if record.file_data:
        return bytes(record.file_data)
    if record.stored_filename:
        path = uploads_dir / Path(record.stored_filename).name
        if path.is_file():
            return path.read_bytes()
    return None


@router.get("/resumes/{resume_id}/file")
def resume_file(resume_id: int, db: Session = Depends(get_db)) -> Response:
    """The original uploaded PDF, to attach to an application email."""
    record = db.query(Resume).filter(Resume.id == resume_id).first()
    data = resume_pdf_bytes(record)
    if data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The original PDF of this resume isn't stored. Upload it again to attach it.",
        )
    safe_name = quote(record.filename or "Resume.pdf")
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{safe_name}"},
    )


@router.get("/resumes", response_model=List[ResumeSummary])
def list_resumes(db: Session = Depends(get_db)) -> List[ResumeSummary]:
    """Return all uploaded resumes with their extracted text length."""
    records = db.query(Resume).order_by(Resume.id.desc()).all()
    return [
        ResumeSummary(
            id=item.id,
            filename=item.filename,
            text_length=len(item.extracted_text or ""),
        )
        for item in records
    ]


@router.post("/analyze-resume/{resume_id}", response_model=ResumeAnalysisResponse)
def analyze_uploaded_resume(
    resume_id: int,
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service_from_request),
) -> ResumeAnalysisResponse:
    """Run AI career analysis on an uploaded resume."""
    record = db.query(Resume).filter(Resume.id == resume_id).first()
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Resume {resume_id} not found.",
        )

    if not record.extracted_text or not record.extracted_text.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Selected resume has no extracted text to analyze.",
        )

    try:
        ai_response = analyze_resume_with_meta(ai_service, record.extracted_text)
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

    return ResumeAnalysisResponse(
        id=record.id,
        filename=record.filename,
        analysis=ai_response.text,
        provider=ai_response.provider,
        model=ai_response.model,
    )
