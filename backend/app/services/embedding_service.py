"""Local embedding generation service for VEYRO AI RAG."""

from __future__ import annotations

import logging
import os
from typing import Callable, List, Optional, Sequence

from chromadb.utils import embedding_functions

logger = logging.getLogger("veyro.embedding_service")

DEFAULT_EMBEDDING_MODEL = "all-MiniLM-L6-v2"


class EmbeddingError(Exception):
    """Raised when embedding generation fails."""


class EmbeddingService:
    """Generates vector embeddings using a configurable local embedding model."""

    def __init__(
        self,
        *,
        model_name: Optional[str] = None,
        embed_fn: Optional[Callable[[Sequence[str]], Sequence[Sequence[float]]]] = None,
    ) -> None:
        # The model is fixed: Chroma's built-in ONNX all-MiniLM-L6-v2. It used to
        # read RAG_EMBEDDING_MODEL, but no other value worked. Switching models
        # later also means deleting chroma_db/ and re-indexing everything.
        if os.getenv("RAG_EMBEDDING_MODEL", "").strip() not in ("", DEFAULT_EMBEDDING_MODEL):
            logger.warning(
                "RAG_EMBEDDING_MODEL is no longer read; using %s.", DEFAULT_EMBEDDING_MODEL
            )
        self.model_name = (model_name or DEFAULT_EMBEDDING_MODEL).strip() or DEFAULT_EMBEDDING_MODEL
        self._embed_fn = embed_fn

    def _get_embed_fn(self) -> Callable[[Sequence[str]], Sequence[Sequence[float]]]:
        """Lazily initialize the local ONNX embedding function."""
        if self._embed_fn is not None:
            return self._embed_fn

        if self.model_name != DEFAULT_EMBEDDING_MODEL:
            raise EmbeddingError(
                f"Unsupported local embedding model '{self.model_name}'. "
                f"Supported local model: '{DEFAULT_EMBEDDING_MODEL}'."
            )

        try:
            self._embed_fn = embedding_functions.DefaultEmbeddingFunction()
            return self._embed_fn
        except Exception as exc:
            logger.error("Failed to initialize embedding model: %s", type(exc).__name__)
            raise EmbeddingError(
                f"Failed to initialize embedding model '{self.model_name}'."
            ) from exc

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]:
        """Generate embedding vectors for a batch of document texts."""
        cleaned = [t.strip() for t in texts if t and t.strip()]
        if not cleaned:
            return []
        if len(cleaned) != len(texts):
            raise EmbeddingError("Cannot embed empty document chunks.")

        try:
            embed_fn = self._get_embed_fn()
            raw_vectors = embed_fn(cleaned)
            return [[float(x) for x in vec] for vec in raw_vectors]
        except EmbeddingError:
            raise
        except Exception as exc:
            logger.error("Document embedding generation failed: %s", type(exc).__name__)
            raise EmbeddingError("Failed to generate document embeddings.") from exc

    def embed_query(self, query: str) -> List[float]:
        """Generate an embedding vector for a single search query."""
        cleaned = (query or "").strip()
        if not cleaned:
            raise EmbeddingError("Query must not be empty.")

        try:
            embed_fn = self._get_embed_fn()
            raw_vectors = embed_fn([cleaned])
            if not raw_vectors:
                raise EmbeddingError("Embedding model returned no vector for query.")
            return [float(x) for x in raw_vectors[0]]
        except EmbeddingError:
            raise
        except Exception as exc:
            logger.error("Query embedding generation failed: %s", type(exc).__name__)
            raise EmbeddingError("Failed to generate query embedding.") from exc

    def get_model_info(self) -> dict:
        """Return safe configuration metadata about the embedding service."""
        return {
            "model": self.model_name,
            "runtime": "local-onnx",
        }
