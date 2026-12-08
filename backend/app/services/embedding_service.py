"""Embedding generation for Veyro AI RAG, using the Gemini embedding API.

This replaced the local ONNX model that ChromaDB downloaded at runtime. An
API keeps the backend small enough for container and serverless hosts, and
the 768-dimension vectors fit the pgvector column on Supabase.
"""

from __future__ import annotations

import logging
from typing import Callable, List, Optional, Sequence

from app.env import env_value
from app.models import EMBEDDING_DIMENSIONS

logger = logging.getLogger("veyro.embedding_service")

DEFAULT_EMBEDDING_MODEL = "gemini-embedding-001"
# Gemini scores even unrelated text around 0.5 (cosine). Measured on real
# resumes: on-topic questions scored 0.67-0.71, unrelated ones 0.50-0.54.
GEMINI_MIN_RELEVANCE = 0.6
_BATCH_SIZE = 100  # Gemini accepts up to 100 texts per embed request

EmbedFn = Callable[[Sequence[str], str], Sequence[Sequence[float]]]


class EmbeddingError(Exception):
    """Raised when embedding generation fails."""


class EmbeddingService:
    """Turns text into 768-dimension vectors.

    embed_fn(texts, task_type) can be injected (tests use a local stand-in);
    otherwise Gemini is called with GEMINI_API_KEY. task_type is
    "RETRIEVAL_DOCUMENT" for indexed chunks and "RETRIEVAL_QUERY" for searches.
    """

    def __init__(
        self,
        *,
        model_name: Optional[str] = None,
        embed_fn: Optional[EmbedFn] = None,
        min_relevance: Optional[float] = None,
    ) -> None:
        self.model_name = (
            model_name or env_value("EMBEDDING_MODEL") or DEFAULT_EMBEDDING_MODEL
        ).strip()
        self._embed_fn = embed_fn
        self._client = None
        # The similarity below which a chunk is treated as unrelated.
        self.min_relevance = (
            min_relevance if min_relevance is not None
            else (0.25 if embed_fn is not None else GEMINI_MIN_RELEVANCE)
        )

    def _gemini_embed(self, texts: Sequence[str], task_type: str) -> List[List[float]]:
        from google import genai
        from google.genai import types

        api_key = env_value("GEMINI_API_KEY")
        if not api_key:
            raise EmbeddingError("GEMINI_API_KEY is not set, so resumes can't be indexed.")
        if self._client is None:
            self._client = genai.Client(api_key=api_key)
        vectors: List[List[float]] = []
        for start in range(0, len(texts), _BATCH_SIZE):
            batch = list(texts[start : start + _BATCH_SIZE])
            result = self._client.models.embed_content(
                model=self.model_name,
                contents=batch,
                config=types.EmbedContentConfig(
                    task_type=task_type, output_dimensionality=EMBEDDING_DIMENSIONS
                ),
            )
            vectors.extend(list(e.values) for e in result.embeddings)
        return vectors

    def _embed(self, texts: Sequence[str], task_type: str) -> List[List[float]]:
        embed_fn = self._embed_fn or self._gemini_embed
        try:
            raw = embed_fn(texts, task_type)
        except EmbeddingError:
            raise
        except Exception as exc:
            logger.error("Embedding request failed: %s", type(exc).__name__)
            raise EmbeddingError("Failed to generate embeddings.") from exc
        vectors = [[float(x) for x in vec] for vec in raw]
        if len(vectors) != len(texts) or any(len(v) != EMBEDDING_DIMENSIONS for v in vectors):
            raise EmbeddingError("Embedding service returned vectors of the wrong shape.")
        return vectors

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]:
        """Generate embedding vectors for a batch of document texts."""
        cleaned = [t.strip() for t in texts if t and t.strip()]
        if not cleaned:
            return []
        if len(cleaned) != len(texts):
            raise EmbeddingError("Cannot embed empty document chunks.")
        return self._embed(cleaned, "RETRIEVAL_DOCUMENT")

    def embed_query(self, query: str) -> List[float]:
        """Generate an embedding vector for a single search query."""
        cleaned = (query or "").strip()
        if not cleaned:
            raise EmbeddingError("Query must not be empty.")
        return self._embed([cleaned], "RETRIEVAL_QUERY")[0]

    def get_model_info(self) -> dict:
        """Return safe configuration metadata about the embedding service."""
        return {
            "model": self.model_name,
            "runtime": "injected" if self._embed_fn else "gemini-api",
            "dimensions": EMBEDDING_DIMENSIONS,
        }
