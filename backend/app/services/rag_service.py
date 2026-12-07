"""RAG indexing and vector database lifecycle management using ChromaDB."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import chromadb
from sqlalchemy.orm import Session

from app.database import BASE_DIR
from app.models import JobDescription, LearningResource, Resume, UserMemory
from app.services.chunking_service import (
    TextChunk,
    chunk_document,
    chunk_pages,
    compute_content_hash,
)
from app.services.embedding_service import EmbeddingService
from app.services.resume_parser import extract_pages_from_pdf

logger = logging.getLogger("veyro.rag_service")

DEFAULT_COLLECTION_NAME = "veyro_knowledge"
DEFAULT_SCOPE = "default"
VALID_SOURCE_TYPES = ("resume", "memory", "job_description", "learning_resource")


def _same_text(pages: Sequence[Tuple[int, str]], stored_text: Optional[str]) -> bool:
    """Return True if PDF page text has the same words as stored resume text.

    Words are compared as a sorted list, so the check still holds when the
    stored text was extracted in a different reading order.
    """
    from_file = sorted(word for _, text in pages for word in text.split())
    return from_file == sorted((stored_text or "").split())


def get_chroma_path() -> Path:
    """Return the configured persistent directory path for ChromaDB."""
    raw = os.getenv("CHROMA_DB_PATH", "").strip()
    if raw:
        return Path(raw)
    return BASE_DIR / "chroma_db"


class RAGService:
    """Manages chunking, embedding, deduplication, and persistence in ChromaDB."""

    def __init__(
        self,
        *,
        chroma_path: Optional[Path] = None,
        collection_name: str = DEFAULT_COLLECTION_NAME,
        embedding_service: Optional[EmbeddingService] = None,
        uploads_dir: Optional[Path] = None,
    ) -> None:
        self.chroma_path = Path(chroma_path) if chroma_path is not None else get_chroma_path()
        self.chroma_path.mkdir(parents=True, exist_ok=True)
        self.collection_name = collection_name
        self.embedding_service = embedding_service or EmbeddingService()
        self.uploads_dir = Path(uploads_dir) if uploads_dir is not None else BASE_DIR / "uploads"

        self.client = chromadb.PersistentClient(path=str(self.chroma_path))
        self.collection = self.client.get_or_create_collection(
            name=self.collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    def close(self) -> None:
        """Close the ChromaDB client cleanly."""
        if hasattr(self.client, "close"):
            try:
                self.client.close()
            except Exception:
                pass

    @staticmethod
    def _source_filter(source_type: str, source_id: int) -> Dict[str, Any]:
        """Build a ChromaDB metadata filter matching a single source."""
        return {
            "$and": [
                {"source_type": source_type},
                {"source_id": int(source_id)},
            ]
        }

    def _get_existing_source_records(self, source_type: str, source_id: int) -> Dict[str, Any]:
        """Return existing Chroma IDs and metadatas for (source_type, source_id)."""
        return self.collection.get(
            where=self._source_filter(source_type, source_id),
            include=["metadatas"],
        )

    def delete_source(self, source_type: str, source_id: int) -> int:
        """Delete all indexed chunks belonging to (source_type, source_id)."""
        if source_type not in VALID_SOURCE_TYPES:
            raise ValueError(f"Unsupported source_type '{source_type}'.")

        existing = self._get_existing_source_records(source_type, source_id)
        ids = existing.get("ids") or []
        if not ids:
            return 0

        self.collection.delete(ids=ids)
        logger.info(
            "Deleted %d indexed chunk(s) for source_type=%s source_id=%s",
            len(ids),
            source_type,
            source_id,
        )
        return len(ids)

    def _index_chunks(
        self,
        *,
        source_type: str,
        source_id: int,
        chunks: Sequence[TextChunk],
        content_hash: str,
        base_metadata: Dict[str, Any],
        force: bool = False,
    ) -> Dict[str, Any]:
        """Chunk, deduplicate, embed, and upsert chunks for a single source."""
        if not chunks:
            return {
                "source_type": source_type,
                "source_id": source_id,
                "status": "skipped_empty",
                "chunks_indexed": 0,
            }

        existing = self._get_existing_source_records(source_type, source_id)
        existing_ids = existing.get("ids") or []
        existing_metas = existing.get("metadatas") or []

        if existing_ids and not force:
            existing_hash = (
                existing_metas[0].get("content_hash")
                if existing_metas and isinstance(existing_metas[0], dict)
                else None
            )
            if existing_hash == content_hash:
                return {
                    "source_type": source_type,
                    "source_id": source_id,
                    "status": "skipped_duplicate",
                    "chunks_indexed": len(existing_ids),
                }

        status = "updated" if existing_ids else "indexed"
        if existing_ids:
            self.collection.delete(ids=existing_ids)

        texts = [chunk.text for chunk in chunks]
        embeddings = self.embedding_service.embed_documents(texts)
        indexed_at = datetime.now(timezone.utc).isoformat()

        ids: List[str] = []
        metadatas: List[Dict[str, Any]] = []
        for chunk in chunks:
            ids.append(f"{source_type}:{source_id}:{chunk.chunk_index}")
            meta: Dict[str, Any] = {
                "source_type": source_type,
                "source_id": int(source_id),
                "chunk_index": int(chunk.chunk_index),
                "content_hash": content_hash,
                "indexed_at": indexed_at,
                "scope": DEFAULT_SCOPE,
            }
            for key, value in base_metadata.items():
                if value is not None:
                    meta[key] = value
            if chunk.page_number is not None:
                meta["page_number"] = int(chunk.page_number)
            if chunk.section:
                meta["section"] = chunk.section
            metadatas.append(meta)

        self.collection.upsert(
            ids=ids,
            embeddings=embeddings,
            documents=texts,
            metadatas=metadatas,
        )

        logger.info(
            "RAG %s source_type=%s source_id=%s chunks=%d",
            status,
            source_type,
            source_id,
            len(ids),
        )
        return {
            "source_type": source_type,
            "source_id": source_id,
            "status": status,
            "chunks_indexed": len(ids),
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
        """Index a single uploaded Resume record into ChromaDB."""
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
        """Index all resumes stored in SQLite."""
        resumes = db.query(Resume).order_by(Resume.id.asc()).all()
        items = [self.index_resume(r, force=force) for r in resumes]
        return self._summarize_batch("resume", items)

    def index_memory(self, memory: UserMemory, *, force: bool = False) -> Dict[str, Any]:
        """Index a single UserMemory record into ChromaDB."""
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
        """Index all user memories stored in SQLite."""
        memories = db.query(UserMemory).order_by(UserMemory.id.asc()).all()
        items = [self.index_memory(m, force=force) for m in memories]
        return self._summarize_batch("memory", items)

    def index_job_description(
        self,
        job: JobDescription,
        *,
        force: bool = False,
    ) -> Dict[str, Any]:
        """Index a JobDescription record into ChromaDB."""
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
        """Index a manually supplied career learning resource into ChromaDB."""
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
        """Bring the vector index back in line with SQLite.

        A save can succeed while indexing fails, and rows can be deleted while
        their chunks stay behind. This removes chunks whose source row is gone
        and indexes rows that have no chunks. Rows already indexed are left alone.
        """
        models = {
            "resume": (Resume, self.index_resume),
            "memory": (UserMemory, self.index_memory),
            "job_description": (JobDescription, self.index_job_description),
            "learning_resource": (LearningResource, self.index_learning_resource),
        }
        all_records = self.collection.get(include=["metadatas"])
        indexed: Dict[str, set] = {t: set() for t in models}
        orphan_ids: List[str] = []
        db_ids = {
            source_type: {row_id for (row_id,) in db.query(model.id).all()}
            for source_type, (model, _) in models.items()
        }

        for chunk_id, meta in zip(all_records.get("ids") or [], all_records.get("metadatas") or []):
            if not isinstance(meta, dict):
                continue
            s_type, s_id = meta.get("source_type"), meta.get("source_id")
            if s_type not in models:
                continue
            if s_id not in db_ids[s_type]:
                orphan_ids.append(chunk_id)
            else:
                indexed[s_type].add(s_id)

        if orphan_ids:
            self.collection.delete(ids=orphan_ids)

        newly_indexed = 0
        for source_type, (model, index_fn) in models.items():
            missing = db_ids[source_type] - indexed[source_type]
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

        if orphan_ids or newly_indexed:
            logger.info(
                "RAG sync removed %d orphan chunk(s) and indexed %d source(s).",
                len(orphan_ids),
                newly_indexed,
            )
        return {"orphan_chunks_removed": len(orphan_ids), "sources_indexed": newly_indexed}

    def get_index_status(self, db: Session) -> Dict[str, Any]:
        """Return SQLite source counts and persistent vector store indexing status."""
        stored_resumes = db.query(Resume).count()
        stored_memories = db.query(UserMemory).count()
        stored_jobs = db.query(JobDescription).count()
        stored_resources = db.query(LearningResource).count()

        all_records = self.collection.get(include=["metadatas"])
        metadatas = all_records.get("metadatas") or []

        unique_sources: Dict[str, set] = {t: set() for t in VALID_SOURCE_TYPES}
        chunk_counts: Dict[str, int] = {t: 0 for t in VALID_SOURCE_TYPES}

        for meta in metadatas:
            if not isinstance(meta, dict):
                continue
            s_type = meta.get("source_type")
            s_id = meta.get("source_id")
            if s_type in unique_sources:
                chunk_counts[s_type] += 1
                if s_id is not None:
                    unique_sources[s_type].add(s_id)

        return {
            "status": "ready",
            "scope": DEFAULT_SCOPE,
            "vector_db": "chromadb",
            "collection_name": self.collection_name,
            "persist_directory": str(self.chroma_path),
            "embedding": self.embedding_service.get_model_info(),
            "total_chunks": len(metadatas),
            "sources": {
                "resumes": {
                    "stored_in_db": stored_resumes,
                    "indexed_documents": len(unique_sources["resume"]),
                    "indexed_chunks": chunk_counts["resume"],
                },
                "memories": {
                    "stored_in_db": stored_memories,
                    "indexed_documents": len(unique_sources["memory"]),
                    "indexed_chunks": chunk_counts["memory"],
                },
                "job_descriptions": {
                    "stored_in_db": stored_jobs,
                    "indexed_documents": len(unique_sources["job_description"]),
                    "indexed_chunks": chunk_counts["job_description"],
                },
                "learning_resources": {
                    "stored_in_db": stored_resources,
                    "indexed_documents": len(unique_sources["learning_resource"]),
                    "indexed_chunks": chunk_counts["learning_resource"],
                },
            },
        }
