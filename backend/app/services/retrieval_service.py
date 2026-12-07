"""Semantic retrieval service for VEYRO AI RAG."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os
from typing import Any, Dict, List, Optional, Sequence

from app.services.rag_service import RAGService, VALID_SOURCE_TYPES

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


def get_retrieval_defaults() -> tuple[int, float]:
    """Read configurable retrieval top_k and min_relevance defaults from env."""
    try:
        top_k = max(1, min(20, int(os.getenv("RAG_TOP_K", str(DEFAULT_TOP_K)))))
    except ValueError:
        top_k = DEFAULT_TOP_K

    try:
        min_rel = float(os.getenv("RAG_MIN_RELEVANCE", str(DEFAULT_MIN_RELEVANCE)))
        min_rel = max(0.0, min(1.0, min_rel))
    except ValueError:
        min_rel = DEFAULT_MIN_RELEVANCE

    return top_k, min_rel


class RetrievalService:
    """Queries ChromaDB with embeddings, metadata filters, and relevance thresholds."""

    def __init__(self, rag_service: RAGService) -> None:
        self.rag_service = rag_service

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
        """Search indexed knowledge chunks relevant to the user query."""
        cleaned_query = (query or "").strip()
        if not cleaned_query:
            return []

        default_top_k, default_min_rel = get_retrieval_defaults()
        eff_top_k = top_k if top_k is not None else default_top_k
        eff_min_rel = min_relevance if min_relevance is not None else default_min_rel

        total_count = self.rag_service.collection.count()
        if total_count == 0:
            return []

        where_clauses: List[Dict[str, Any]] = []
        if source_types:
            valid = [s for s in source_types if s in VALID_SOURCE_TYPES]
            if not valid:
                return []
            if len(valid) == 1:
                where_clauses.append({"source_type": valid[0]})
            else:
                where_clauses.append({"source_type": {"$in": valid}})

        if source_id is not None:
            where_clauses.append({"source_id": int(source_id)})

        if active_resume_id is not None:
            # Keep chunks from other sources, but only the active resume's chunks,
            # so older uploads don't leak into answers.
            where_clauses.append(
                {
                    "$or": [
                        {"source_type": {"$ne": "resume"}},
                        {"resume_id": int(active_resume_id)},
                    ]
                }
            )

        where_filter: Optional[Dict[str, Any]] = None
        if len(where_clauses) == 1:
            where_filter = where_clauses[0]
        elif len(where_clauses) > 1:
            where_filter = {"$and": where_clauses}

        query_embedding = self.rag_service.embedding_service.embed_query(cleaned_query)
        n_results = min(max(eff_top_k * 2, eff_top_k), total_count)

        query_kwargs: Dict[str, Any] = {
            "query_embeddings": [query_embedding],
            "n_results": n_results,
            "include": ["documents", "metadatas", "distances"],
        }
        if where_filter is not None:
            query_kwargs["where"] = where_filter

        raw = self.rag_service.collection.query(**query_kwargs)

        docs = (raw.get("documents") or [[]])[0]
        metas = (raw.get("metadatas") or [[]])[0]
        dists = (raw.get("distances") or [[]])[0]

        hits: List[RetrievedChunk] = []
        for doc_text, meta, distance in zip(docs, metas, dists):
            if not doc_text or not isinstance(meta, dict):
                continue

            # Cosine distance in ChromaDB is 1 - cosine_similarity (0 = identical)
            score = round(max(0.0, min(1.0, 1.0 - float(distance))), 4)
            if score < eff_min_rel:
                continue

            raw_page = meta.get("page_number")
            page_number = int(raw_page) if isinstance(raw_page, (int, float)) else None

            hits.append(
                RetrievedChunk(
                    text=doc_text,
                    source_type=str(meta.get("source_type", "unknown")),
                    source_id=int(meta.get("source_id", 0)),
                    filename=str(meta.get("filename", "")),
                    title=str(meta["title"]) if meta.get("title") is not None else None,
                    page_number=page_number,
                    chunk_index=int(meta.get("chunk_index", 0)),
                    relevance_score=score,
                    metadata=dict(meta),
                )
            )

        hits.sort(key=lambda item: item.relevance_score, reverse=True)
        return hits[:eff_top_k]
