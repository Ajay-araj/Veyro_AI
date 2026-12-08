"""Semantic retrieval service for VEYRO AI RAG."""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import math
import os
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import Float, cast, or_, text
from sqlalchemy.orm import Session
from sqlalchemy.types import UserDefinedType

from app.database import UserScopeError, bind_user
from app.models import KnowledgeChunk
from app.services.rag_service import RAGService, VALID_SOURCE_TYPES


class VectorText(UserDefinedType):
    """CAST target for the query vector on pgvector."""

    cache_ok = True

    def get_col_spec(self, **_kw) -> str:
        return "vector"

logger = logging.getLogger("veyro.retrieval_service")

DEFAULT_TOP_K = 5
DEFAULT_MIN_RELEVANCE = 0.25


@dataclass(frozen=True)
class RetrievedChunk:
    """A ranked vector search hit with normalized similarity and source metadata."""

    text: str
    source_type: str
    source_id: int
    filename: str
    title: Optional[str]
    page_number: Optional[int]
    chunk_index: int
    relevance_score: float
    metadata: Dict[str, Any]


def get_retrieval_defaults(model_min_relevance: float = DEFAULT_MIN_RELEVANCE) -> tuple[int, float]:
    """top_k and min_relevance: RAG_TOP_K / RAG_MIN_RELEVANCE from env, else defaults.

    The min_relevance default comes from the embedding model, because each
    model has its own similarity range.
    """
    try:
        top_k = max(1, min(20, int(os.getenv("RAG_TOP_K", str(DEFAULT_TOP_K)))))
    except ValueError:
        top_k = DEFAULT_TOP_K

    raw = os.getenv("RAG_MIN_RELEVANCE", "").strip()
    try:
        min_rel = max(0.0, min(1.0, float(raw))) if raw else model_min_relevance
    except ValueError:
        min_rel = model_min_relevance

    return top_k, min_rel


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if not norm_a or not norm_b:
        return 0.0
    return dot / (norm_a * norm_b)


_PGVECTOR_CACHE: Dict[str, bool] = {}


def _uses_pgvector(db: Session) -> bool:
    """True when knowledge_chunks.embedding is a pgvector column."""
    bind = db.get_bind()
    if bind.dialect.name != "postgresql":
        return False
    key = str(bind.url)
    if key not in _PGVECTOR_CACHE:
        udt = db.execute(
            text(
                "SELECT udt_name FROM information_schema.columns "
                "WHERE table_name = 'knowledge_chunks' AND column_name = 'embedding'"
            )
        ).scalar()
        _PGVECTOR_CACHE[key] = udt == "vector"
    return _PGVECTOR_CACHE[key]


class RetrievalService:
    """Searches one user's knowledge chunks by embedding similarity.

    The app keeps one unbound instance; routers call for_user() to get one
    bound to the signed-in user, and only a bound instance can search.
    """

    def __init__(self, rag_service: RAGService, user_id: Optional[int] = None) -> None:
        self.rag_service = rag_service
        self.user_id = user_id

    def for_user(self, user_id: int) -> "RetrievalService":
        return RetrievalService(self.rag_service, user_id)

    def search(
        self,
        query: str,
        *,
        top_k: Optional[int] = None,
        min_relevance: Optional[float] = None,
        source_types: Optional[Sequence[str]] = None,
        source_id: Optional[int] = None,
        active_resume_id: Optional[int] = None,
    ) -> List[RetrievedChunk]:
        """Search the user's indexed chunks relevant to the query."""
        if self.user_id is None:
            raise UserScopeError("RetrievalService.search needs a user; use for_user().")
        cleaned_query = (query or "").strip()
        if not cleaned_query:
            return []

        default_top_k, default_min_rel = get_retrieval_defaults(
            self.rag_service.embedding_service.min_relevance
        )
        eff_top_k = top_k if top_k is not None else default_top_k
        eff_min_rel = min_relevance if min_relevance is not None else default_min_rel

        valid_types: Optional[List[str]] = None
        if source_types:
            valid_types = [s for s in source_types if s in VALID_SOURCE_TYPES]
            if not valid_types:
                return []

        db = bind_user(self.rag_service.session_factory(), self.user_id)
        try:
            q = db.query(KnowledgeChunk)
            if valid_types:
                q = q.filter(KnowledgeChunk.source_type.in_(valid_types))
            if source_id is not None:
                q = q.filter(KnowledgeChunk.source_id == int(source_id))
            if active_resume_id is not None:
                # Keep other sources, but only the active resume's chunks, so
                # older uploads don't leak into answers.
                q = q.filter(
                    or_(
                        KnowledgeChunk.source_type != "resume",
                        KnowledgeChunk.source_id == int(active_resume_id),
                    )
                )
            if not db.query(q.exists()).scalar():
                return []

            query_embedding = self.rag_service.embedding_service.embed_query(cleaned_query)
            n_results = max(eff_top_k * 2, eff_top_k)

            if _uses_pgvector(db):
                distance = KnowledgeChunk.embedding.op("<=>", return_type=Float())(
                    cast(
                        "[" + ",".join(repr(float(x)) for x in query_embedding) + "]",
                        VectorText(),
                    )
                )
                scored = [
                    (chunk, 1.0 - float(dist))
                    for chunk, dist in q.add_columns(distance.label("distance"))
                    .order_by(distance)
                    .limit(n_results)
                    .all()
                ]
            else:
                scored = [(chunk, _cosine(query_embedding, chunk.embedding)) for chunk in q.all()]
                scored.sort(key=lambda pair: pair[1], reverse=True)
                scored = scored[:n_results]
        finally:
            db.close()

        hits: List[RetrievedChunk] = []
        for chunk, similarity in scored:
            score = round(max(0.0, min(1.0, similarity)), 4)
            if score < eff_min_rel or not chunk.text:
                continue
            try:
                meta = json.loads(chunk.metadata_json or "{}")
            except ValueError:
                meta = {}
            raw_page = meta.get("page_number")
            hits.append(
                RetrievedChunk(
                    text=chunk.text,
                    source_type=chunk.source_type,
                    source_id=int(chunk.source_id),
                    filename=str(meta.get("filename", "")),
                    title=str(meta["title"]) if meta.get("title") is not None else None,
                    page_number=int(raw_page) if isinstance(raw_page, (int, float)) else None,
                    chunk_index=int(chunk.chunk_index),
                    relevance_score=score,
                    metadata=meta,
                )
            )

        hits.sort(key=lambda item: item.relevance_score, reverse=True)
        return hits[:eff_top_k]
