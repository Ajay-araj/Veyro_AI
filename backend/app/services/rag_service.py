"""RAG indexing: chunk, embed and store user documents in the knowledge_chunks table.

This replaced ChromaDB. Chunks live in the main database next to the rows they
came from, each owned by that row's user. On Postgres with pgvector, search
runs in the database (see retrieval_service).
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import BASE_DIR, SessionLocal, allow_all_users, bind_user
from app.models import JobDescription, KnowledgeChunk, LearningResource, Resume, UserMemory
from app.services.chunking_service import (
    TextChunk,
    chunk_document,
    chunk_pages,
    compute_content_hash,
)
from app.services.embedding_service import EmbeddingService
from app.services.resume_parser import extract_pages_from_pdf

logger = logging.getLogger("veyro.rag_service")

DEFAULT_SCOPE = "default"
VALID_SOURCE_TYPES = ("resume", "memory", "job_description", "learning_resource")


def _same_text(pages: Sequence[Tuple[int, str]], stored_text: Optional[str]) -> bool:
    """Return True if PDF page text has the same words as stored resume text.

    Words are compared as a sorted list, so the check still holds when the
    stored text was extracted in a different reading order.
    """
    from_file = sorted(word for _, text in pages for word in text.split())
    return from_file == sorted((stored_text or "").split())


class RAGService:
    """Chunks, embeds, deduplicates and stores documents in knowledge_chunks."""

    def __init__(
        self,
        *,
        session_factory: Optional[Callable[[], Session]] = None,
        embedding_service: Optional[EmbeddingService] = None,
        uploads_dir: Optional[Path] = None,
    ) -> None:
        self.session_factory = session_factory or SessionLocal
        self.embedding_service = embedding_service or EmbeddingService()
        self.uploads_dir = Path(uploads_dir) if uploads_dir is not None else BASE_DIR / "uploads"

    def close(self) -> None:
        """Nothing to release: chunks live in the main database."""

    def _session(self, user_id: Optional[int]) -> Session:
        db = self.session_factory()
        if user_id is None:
            return allow_all_users(db)
        return bind_user(db, user_id)

    def delete_source(self, source_type: str, source_id: int, *, user_id: Optional[int] = None) -> int:
        """Delete all chunks of (source_type, source_id); only the user's own when user_id is given."""
        if source_type not in VALID_SOURCE_TYPES:
            raise ValueError(f"Unsupported source_type '{source_type}'.")
        db = self._session(user_id)
        try:
            deleted = (
                db.query(KnowledgeChunk)
                .filter(KnowledgeChunk.source_type == source_type, KnowledgeChunk.source_id == int(source_id))
                .delete(synchronize_session=False)
            )
            db.commit()
        finally:
            db.close()
        if deleted:
            logger.info(
                "Deleted %d indexed chunk(s) for source_type=%s source_id=%s",
                deleted,
                source_type,
                source_id,
            )
        return deleted

    def _index_chunks(
        self,
        *,
        user_id: int,
        source_type: str,
        source_id: int,
        chunks: Sequence[TextChunk],
        content_hash: str,
        base_metadata: Dict[str, Any],
        force: bool = False,
    ) -> Dict[str, Any]:
        """Embed and store chunks for one source, skipping unchanged content."""
        if not chunks:
            return {
                "source_type": source_type,
                "source_id": source_id,
                "status": "skipped_empty",
                "chunks_indexed": 0,
            }

        db = self._session(user_id)
        try:
            existing = (
                db.query(KnowledgeChunk.content_hash)
                .filter(KnowledgeChunk.source_type == source_type, KnowledgeChunk.source_id == int(source_id))
                .all()
            )
            if existing and not force and existing[0][0] == content_hash:
                return {
                    "source_type": source_type,
                    "source_id": source_id,
                    "status": "skipped_duplicate",
                    "chunks_indexed": len(existing),
                }

            # Embed before deleting, so a failed embedding keeps the old chunks.
            texts = [chunk.text for chunk in chunks]
            embeddings = self.embedding_service.embed_documents(texts)
            status = "updated" if existing else "indexed"
            db.query(KnowledgeChunk).filter(
                KnowledgeChunk.source_type == source_type, KnowledgeChunk.source_id == int(source_id)
            ).delete(synchronize_session=False)

            indexed_at = datetime.now(timezone.utc)
            for chunk, vector in zip(chunks, embeddings):
                meta: Dict[str, Any] = {
                    "source_type": source_type,
                    "source_id": int(source_id),
                    "chunk_index": int(chunk.chunk_index),
                    "content_hash": content_hash,
                    "indexed_at": indexed_at.isoformat(),
                    "scope": DEFAULT_SCOPE,
                }
                for key, value in base_metadata.items():
                    if value is not None:
                        meta[key] = value
                if chunk.page_number is not None:
                    meta["page_number"] = int(chunk.page_number)
                if chunk.section:
                    meta["section"] = chunk.section
                db.add(
                    KnowledgeChunk(
                        user_id=user_id,
                        source_type=source_type,
                        source_id=int(source_id),
                        chunk_index=int(chunk.chunk_index),
                        text=chunk.text,
                        content_hash=content_hash,
                        metadata_json=json.dumps(meta),
                        embedding=vector,
                        embedding_model=self.embedding_service.model_name,
                        indexed_at=indexed_at,
                    )
                )
            db.commit()
        finally:
            db.close()

        logger.info(
            "RAG %s source_type=%s source_id=%s chunks=%d",
            status,
            source_type,
            source_id,
            len(chunks),
        )
        return {
            "source_type": source_type,
            "source_id": source_id,
            "status": status,
            "chunks_indexed": len(chunks),
        }

    def _resolve_resume_pages(self, resume: Resume) -> List[Tuple[Optional[int], str]]:
        """Return (page_number, text) pairs from PDF file on disk if present, else DB text."""
        stored_name = getattr(resume, "stored_filename", None)
        candidate_path = self.uploads_dir / Path(stored_name or resume.filename).name
        if candidate_path.exists():
            try:
                pages = extract_pages_from_pdf(candidate_path)
                # Rows from before stored_filename existed point at the original
                # name, which a later upload with the same name may have reused.
                # Only trust that file if its text matches what this row stored.
                if pages and not stored_name and not _same_text(pages, resume.extracted_text):
                    logger.warning(
                        "File %s does not match resume_id=%s; using stored text.",
                        candidate_path.name,
                        resume.id,
                    )
                    pages = []
                if pages:
                    return [(page_num, text) for page_num, text in pages]
            except Exception as exc:
                logger.warning(
                    "Could not read page numbers for resume_id=%s (%s); falling back to stored text.",
                    resume.id,
                    type(exc).__name__,
                )
        return [(None, resume.extracted_text or "")]

    def index_resume(self, resume: Resume, *, force: bool = False) -> Dict[str, Any]:
        """Index a single uploaded Resume record into the knowledge index."""
        text = (resume.extracted_text or "").strip()
        if not text:
            return {
                "source_type": "resume",
                "source_id": resume.id,
                "filename": resume.filename,
                "status": "skipped_empty",
                "chunks_indexed": 0,
            }

        pages = self._resolve_resume_pages(resume)
        chunks = chunk_pages(pages)
        combined_text = "\n\n".join(page_text for _, page_text in pages)
        content_hash = compute_content_hash(combined_text)

        result = self._index_chunks(
            user_id=resume.user_id,
            source_type="resume",
            source_id=resume.id,
            chunks=chunks,
            content_hash=content_hash,
            base_metadata={
                "resume_id": int(resume.id),
                "filename": resume.filename,
            },
            force=force,
        )
        result["filename"] = resume.filename
        return result

    def index_all_resumes(self, db: Session, *, force: bool = False) -> Dict[str, Any]:
        """Index all resumes in the database."""
        resumes = db.query(Resume).order_by(Resume.id.asc()).all()
        items = [self.index_resume(r, force=force) for r in resumes]
        return self._summarize_batch("resume", items)

    def index_memory(self, memory: UserMemory, *, force: bool = False) -> Dict[str, Any]:
        """Index a single UserMemory record into the knowledge index."""
        raw_memory = (memory.memory or "").strip()
        if not raw_memory:
            return {
                "source_type": "memory",
                "source_id": memory.id,
                "status": "skipped_empty",
                "chunks_indexed": 0,
            }

        formatted = f"User memory ({memory.category}): {raw_memory}"
        chunks = chunk_document(formatted)
        content_hash = compute_content_hash(formatted)
        return self._index_chunks(
            user_id=memory.user_id,
            source_type="memory",
            source_id=memory.id,
            chunks=chunks,
            content_hash=content_hash,
            base_metadata={
                "memory_id": int(memory.id),
                "category": memory.category,
                "filename": f"memory:{memory.category}",
            },
            force=force,
        )

    def index_all_memories(self, db: Session, *, force: bool = False) -> Dict[str, Any]:
        """Index all user memories in the database."""
        memories = db.query(UserMemory).order_by(UserMemory.id.asc()).all()
        items = [self.index_memory(m, force=force) for m in memories]
        return self._summarize_batch("memory", items)

    def index_job_description(
        self,
        job: JobDescription,
        *,
        force: bool = False,
    ) -> Dict[str, Any]:
        """Index a JobDescription record into the knowledge index."""
        desc = (job.description or "").strip()
        if not desc:
            return {
                "source_type": "job_description",
                "source_id": job.id,
                "title": job.title,
                "status": "skipped_empty",
                "chunks_indexed": 0,
            }

        header = f"Job Title: {job.title}"
        if job.company:
            header += f"\nCompany: {job.company}"
        full_text = f"{header}\n\n{desc}"

        chunks = chunk_document(full_text)
        content_hash = compute_content_hash(full_text)
        result = self._index_chunks(
            user_id=job.user_id,
            source_type="job_description",
            source_id=job.id,
            chunks=chunks,
            content_hash=content_hash,
            base_metadata={
                "job_description_id": int(job.id),
                "title": job.title,
                "company": job.company,
                "filename": job.title,
            },
            force=force,
        )
        result["title"] = job.title
        return result

    def index_learning_resource(
        self,
        resource: LearningResource,
        *,
        force: bool = False,
    ) -> Dict[str, Any]:
        """Index a manually supplied career learning resource into the knowledge index."""
        content = (resource.content or "").strip()
        if not content:
            return {
                "source_type": "learning_resource",
                "source_id": resource.id,
                "filename": resource.filename,
                "status": "skipped_empty",
                "chunks_indexed": 0,
            }

        header = f"Learning Resource: {resource.title}"
        if resource.source_info:
            header += f"\nSource: {resource.source_info}"
        full_text = f"{header}\n\n{content}"

        chunks = chunk_document(full_text)
        content_hash = compute_content_hash(full_text)
        result = self._index_chunks(
            user_id=resource.user_id,
            source_type="learning_resource",
            source_id=resource.id,
            chunks=chunks,
            content_hash=content_hash,
            base_metadata={
                "learning_resource_id": int(resource.id),
                "title": resource.title,
                "filename": resource.filename,
                "source_info": resource.source_info,
            },
            force=force,
        )
        result["filename"] = resource.filename
        result["title"] = resource.title
        return result

    @staticmethod
    def _summarize_batch(source_type: str, items: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Summarize batch indexing results."""
        return {
            "source_type": source_type,
            "total_records": len(items),
            "indexed": sum(1 for i in items if i["status"] == "indexed"),
            "updated": sum(1 for i in items if i["status"] == "updated"),
            "skipped_duplicate": sum(1 for i in items if i["status"] == "skipped_duplicate"),
            "skipped_empty": sum(1 for i in items if i["status"] == "skipped_empty"),
            "total_chunks": sum(i["chunks_indexed"] for i in items),
            "items": items,
        }

    def sync_with_database(self, db: Session) -> Dict[str, int]:
        """Bring the knowledge index back in line with the source rows, for every user.

        A save can succeed while indexing fails, and rows can be deleted while
        their chunks stay behind. This removes chunks whose source row is gone
        and indexes rows that have no chunks. Rows already indexed are left alone.
        """
        allow_all_users(db)
        models = {
            "resume": (Resume, self.index_resume),
            "memory": (UserMemory, self.index_memory),
            "job_description": (JobDescription, self.index_job_description),
            "learning_resource": (LearningResource, self.index_learning_resource),
        }
        orphans_removed = 0
        newly_indexed = 0
        for source_type, (model, index_fn) in models.items():
            db_ids = {row_id for (row_id,) in db.query(model.id).all()}
            indexed_ids = {
                row_id
                for (row_id,) in db.query(KnowledgeChunk.source_id)
                .filter(KnowledgeChunk.source_type == source_type)
                .distinct()
                .all()
            }
            orphan_ids = indexed_ids - db_ids
            if orphan_ids:
                orphans_removed += (
                    db.query(KnowledgeChunk)
                    .filter(
                        KnowledgeChunk.source_type == source_type,
                        KnowledgeChunk.source_id.in_(orphan_ids),
                    )
                    .delete(synchronize_session=False)
                )
                db.commit()
            missing = db_ids - indexed_ids
            if not missing:
                continue
            for record in db.query(model).filter(model.id.in_(missing)).all():
                try:
                    index_fn(record)
                    newly_indexed += 1
                except Exception as exc:
                    logger.warning(
                        "Sync could not index %s id=%s (%s).",
                        source_type,
                        record.id,
                        type(exc).__name__,
                    )

        if orphans_removed or newly_indexed:
            logger.info(
                "RAG sync removed %d orphan chunk(s) and indexed %d source(s).",
                orphans_removed,
                newly_indexed,
            )
        return {"orphan_chunks_removed": orphans_removed, "sources_indexed": newly_indexed}

    def get_index_status(self, db: Session) -> Dict[str, Any]:
        """Return the user's source counts and how much of it is indexed.

        db must be bound to a user; every count below is that user's only.
        """
        counts = dict(
            db.query(KnowledgeChunk.source_type, func.count(KnowledgeChunk.id))
            .group_by(KnowledgeChunk.source_type)
            .all()
        )
        docs = dict(
            db.query(KnowledgeChunk.source_type, func.count(func.distinct(KnowledgeChunk.source_id)))
            .group_by(KnowledgeChunk.source_type)
            .all()
        )

        def block(model, source_type: str) -> Dict[str, int]:
            return {
                "stored_in_db": db.query(model).count(),
                "indexed_documents": int(docs.get(source_type, 0)),
                "indexed_chunks": int(counts.get(source_type, 0)),
            }

        return {
            "status": "ready",
            "scope": DEFAULT_SCOPE,
            "vector_db": "postgres" if db.get_bind().dialect.name == "postgresql" else "sqlite",
            "embedding": self.embedding_service.get_model_info(),
            "total_chunks": int(sum(counts.values())),
            "sources": {
                "resumes": block(Resume, "resume"),
                "memories": block(UserMemory, "memory"),
                "job_descriptions": block(JobDescription, "job_description"),
                "learning_resources": block(LearningResource, "learning_resource"),
            },
        }
