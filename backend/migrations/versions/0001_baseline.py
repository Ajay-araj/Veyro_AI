"""Baseline: the schema as it was before Alembic was added.

Databases created earlier by Base.metadata.create_all already have these
tables, so each table is only created if it is missing, and the
resumes.stored_filename column is only added if it is missing.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-07
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_baseline"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if not _has_table("user_memories"):
        op.create_table(
            "user_memories",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("category", sa.String(100), nullable=False),
            sa.Column("memory", sa.Text(), nullable=False),
        )
        op.create_index("ix_user_memories_id", "user_memories", ["id"])

    if not _has_table("resumes"):
        op.create_table(
            "resumes",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("filename", sa.String(255), nullable=False),
            sa.Column("stored_filename", sa.String(255), nullable=True),
            sa.Column("extracted_text", sa.Text(), nullable=False),
        )
        op.create_index("ix_resumes_id", "resumes", ["id"])
    else:
        columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("resumes")}
        if "stored_filename" not in columns:
            op.add_column("resumes", sa.Column("stored_filename", sa.String(255), nullable=True))

    if not _has_table("job_descriptions"):
        op.create_table(
            "job_descriptions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("company", sa.String(255), nullable=True),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("created_at", sa.String(64), nullable=False),
        )
        op.create_index("ix_job_descriptions_id", "job_descriptions", ["id"])

    if not _has_table("learning_resources"):
        op.create_table(
            "learning_resources",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("filename", sa.String(255), nullable=False),
            sa.Column("source_info", sa.String(500), nullable=True),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("created_at", sa.String(64), nullable=False),
        )
        op.create_index("ix_learning_resources_id", "learning_resources", ["id"])

    if not _has_table("discovered_jobs"):
        op.create_table(
            "discovered_jobs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("external_id", sa.String(255), nullable=True),
            sa.Column("source", sa.String(100), nullable=False),
            sa.Column("source_url", sa.String(1000), nullable=False, unique=True),
            sa.Column("dedupe_key", sa.String(255), nullable=False),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("company", sa.String(255), nullable=True),
            sa.Column("location", sa.String(255), nullable=True),
            sa.Column("work_mode", sa.String(50), nullable=True),
            sa.Column("experience_required", sa.String(255), nullable=True),
            sa.Column("required_skills_json", sa.Text(), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("posted_at", sa.String(64), nullable=True),
            sa.Column("retrieved_at", sa.String(64), nullable=False),
        )
        op.create_index("ix_discovered_jobs_id", "discovered_jobs", ["id"])
        op.create_index("ix_discovered_jobs_dedupe_key", "discovered_jobs", ["dedupe_key"])


def downgrade() -> None:
    for table in (
        "discovered_jobs",
        "learning_resources",
        "job_descriptions",
        "resumes",
        "user_memories",
    ):
        op.drop_table(table)
