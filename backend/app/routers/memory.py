"""Memory CRUD router for VEYRO AI with automatic RAG vector index sync."""

import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.database import get_db, session_user_id
from app.schemas import MemoryCreate, MemoryDeleteResponse, MemoryResponse
from app.services.memory_service import delete_memory, get_memories, save_memory
from app.services.rag_service import RAGService

logger = logging.getLogger("veyro.memory")

router = APIRouter(tags=["memory"])


def get_optional_rag_service(request: Request) -> Optional[RAGService]:
    """Return RAGService if initialized on app state."""
    return getattr(request.app.state, "rag_service", None)


@router.get("/memory", response_model=List[MemoryResponse])
def list_memories(db: Session = Depends(get_db)) -> List[MemoryResponse]:
    """Return all saved user memories."""
    return get_memories(db)


@router.post("/memory", response_model=MemoryResponse, status_code=status.HTTP_201_CREATED)
def create_memory(
    payload: MemoryCreate,
    db: Session = Depends(get_db),
    rag_service: Optional[RAGService] = Depends(get_optional_rag_service),
) -> MemoryResponse:
    """Save a new user memory and sync it into the vector index."""
    if not payload.category.strip() or not payload.memory.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Both category and memory are required.",
        )

    record = save_memory(db, payload.category, payload.memory)
    if rag_service is not None:
        try:
            rag_service.index_memory(record)
        except Exception as exc:
            logger.warning(
                "Memory id=%s saved to SQLite but vector indexing failed: %s",
                record.id,
                type(exc).__name__,
            )
    return record


@router.delete("/memory/{memory_id}", response_model=MemoryDeleteResponse)
def remove_memory(
    memory_id: int,
    db: Session = Depends(get_db),
    rag_service: Optional[RAGService] = Depends(get_optional_rag_service),
) -> MemoryDeleteResponse:
    """Delete an existing user memory by ID and remove its vector chunks."""
    deleted = delete_memory(db, memory_id)
    if deleted is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Memory {memory_id} not found.",
        )

    if rag_service is not None:
        try:
            rag_service.delete_source("memory", memory_id, user_id=session_user_id(db))
        except Exception as exc:
            logger.warning(
                "Memory id=%s deleted from SQLite but vector cleanup failed: %s",
                memory_id,
                type(exc).__name__,
            )

    return MemoryDeleteResponse(
        message="Memory deleted successfully.",
        deleted_id=memory_id,
    )
