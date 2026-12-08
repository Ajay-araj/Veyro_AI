"""Applications: demo flag, how it was sent, the contact email, and when a demo reply is due.

Revision ID: 0008_application_email_demo
Revises: 0007_knowledge_chunks
Create Date: 2026-12-09
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0008_application_email_demo"
down_revision: Union[str, Sequence[str], None] = "0007_knowledge_chunks"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("job_applications") as batch:
        batch.add_column(
            sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.add_column(sa.Column("applied_via", sa.String(20), nullable=True))
        batch.add_column(sa.Column("contact_email", sa.String(255), nullable=True))
        batch.add_column(sa.Column("reply_due_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("job_applications") as batch:
        batch.drop_column("reply_due_at")
        batch.drop_column("contact_email")
        batch.drop_column("applied_via")
        batch.drop_column("is_demo")
