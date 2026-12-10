"""Keep each resume's PDF in the database (file_data).

Hosted servers (Render, Railway) wipe files written to disk on every restart,
so a resume saved only in backend/uploads/ would be lost. Existing rows are
filled from backend/uploads/ when the file is there.

Revision ID: 0010_resume_file_data
Revises: 0009_messages_interviews
Create Date: 2026-12-10
"""

from pathlib import Path
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0010_resume_file_data"
down_revision: Union[str, Sequence[str], None] = "0009_messages_interviews"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_UPLOADS = Path(__file__).resolve().parents[2] / "uploads"


def upgrade() -> None:
    with op.batch_alter_table("resumes") as batch:
        batch.add_column(sa.Column("file_data", sa.LargeBinary(), nullable=True))

    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id, stored_filename FROM resumes WHERE stored_filename IS NOT NULL")).fetchall()
    for resume_id, stored in rows:
        path = _UPLOADS / Path(stored).name
        if path.is_file():
            bind.execute(
                sa.text("UPDATE resumes SET file_data = :data WHERE id = :id"),
                {"data": path.read_bytes(), "id": resume_id},
            )


def downgrade() -> None:
    with op.batch_alter_table("resumes") as batch:
        batch.drop_column("file_data")
