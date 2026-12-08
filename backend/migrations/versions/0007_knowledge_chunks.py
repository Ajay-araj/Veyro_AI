"""Store RAG chunks and their embeddings in the database (replaces ChromaDB).

On Postgres with the pgvector extension (Supabase has it), the embedding is a
vector(768) column with an HNSW cosine index. Elsewhere (SQLite, or Postgres
without pgvector) it is TEXT holding a JSON list, and similarity is computed
in Python.

Revision ID: 0007_knowledge_chunks
Revises: 0006_users_ownership
Create Date: 2026-12-08
"""

import logging
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.types import UserDefinedType

revision: str = "0007_knowledge_chunks"
down_revision: Union[str, Sequence[str], None] = "0006_users_ownership"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.0007")

DIMENSIONS = 768


class _Vector(UserDefinedType):
    cache_ok = True

    def get_col_spec(self, **_kw) -> str:
        return f"vector({DIMENSIONS})"


def _pgvector_available(bind) -> bool:
    if bind.dialect.name != "postgresql":
        return False
    found = bind.execute(
        sa.text("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'")
    ).first()
    return found is not None


def upgrade() -> None:
    bind = op.get_bind()
    use_pgvector = _pgvector_available(bind)
    if use_pgvector:
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    elif bind.dialect.name == "postgresql":
        logger.warning("pgvector is not installed; embeddings will be stored as text.")

    op.create_table(
        "knowledge_chunks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE", name="fk_knowledge_chunks_user_id"),
            nullable=False,
        ),
        sa.Column("source_type", sa.String(30), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("metadata_json", sa.Text(), nullable=False),
        sa.Column("embedding", _Vector() if use_pgvector else sa.Text(), nullable=False),
        sa.Column("embedding_model", sa.String(100), nullable=False),
        sa.Column("indexed_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("source_type", "source_id", "chunk_index", name="uq_knowledge_chunk"),
    )
    op.create_index("ix_knowledge_chunks_user_id", "knowledge_chunks", ["user_id"])
    op.create_index(
        "ix_knowledge_chunks_source", "knowledge_chunks", ["source_type", "source_id"]
    )
    if use_pgvector:
        op.execute(
            "CREATE INDEX ix_knowledge_chunks_embedding ON knowledge_chunks "
            "USING hnsw (embedding vector_cosine_ops)"
        )


def downgrade() -> None:
    op.drop_table("knowledge_chunks")
