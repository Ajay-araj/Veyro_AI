"""Shared test helpers: user-bound sessions and an offline embedder."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import math
import re
from typing import List, Sequence

from sqlalchemy.orm import Session

from app.database import bind_user
from app.models import EMBEDDING_DIMENSIONS, User
from app.services.embedding_service import EmbeddingService

TEST_USER_ID = 1

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have",
    "i", "in", "is", "it", "my", "of", "on", "or", "the", "to", "was", "with",
}


def _tokens(text: str) -> List[str]:
    words = re.findall(r"[a-z0-9+#]+", text.lower())
    return [w for w in words if w not in _STOPWORDS]


def hashing_embed(texts: Sequence[str], _task_type: str = "") -> List[List[float]]:
    """Deterministic bag-of-words vectors: shared words give a high cosine."""
    vectors = []
    for text in texts:
        vec = [0.0] * EMBEDDING_DIMENSIONS
        for token in _tokens(text):
            slot = int(hashlib.md5(token.encode()).hexdigest(), 16) % EMBEDDING_DIMENSIONS
            vec[slot] += 1.0
        vec = [math.sqrt(v) for v in vec]  # damp repeated words
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        vectors.append([v / norm for v in vec])
    return vectors


def fake_embeddings() -> EmbeddingService:
    return EmbeddingService(model_name="test-hashing", embed_fn=hashing_embed)


def user_sessionmaker(engine, user_id: int = TEST_USER_ID):
    """A session factory whose sessions belong to user_id (and the user row exists)."""
    with Session(engine) as db:
        if db.get(User, user_id) is None:
            db.add(User(id=user_id, created_at=datetime.now(timezone.utc)))
            db.commit()

    def factory() -> Session:
        return bind_user(Session(engine, autoflush=False), user_id)

    return factory
