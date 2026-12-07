"""CRUD operations for user memories."""

import re
from typing import List, Optional
from sqlalchemy.orm import Session

from app.models import UserMemory


def _normalize(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def save_memory(db: Session, category: str, memory: str) -> UserMemory:
    """Create and persist a user memory record, avoiding exact duplicates."""
    clean_category = category.strip()
    clean_memory = memory.strip()

    # Treat "Knows Python" and "knows python." as the same memory.
    key = _normalize(clean_memory)
    for existing in db.query(UserMemory).filter(UserMemory.category == clean_category).all():
        if _normalize(existing.memory or "") == key:
            return existing

    record = UserMemory(category=clean_category, memory=clean_memory)
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def get_memories(db: Session) -> List[UserMemory]:
    """Return all saved user memories ordered by ID ascending."""
    return db.query(UserMemory).order_by(UserMemory.id.asc()).all()


def delete_memory(db: Session, memory_id: int) -> Optional[UserMemory]:
    """Delete a user memory by ID and return the deleted record, or None if not found."""
    record = db.query(UserMemory).filter(UserMemory.id == memory_id).first()
    if record is None:
        return None
    db.delete(record)
    db.commit()
    return record
