"""Messages section (inbox_messages) and interview details on applications.

Revision ID: 0009_messages_interviews
Revises: 0008_application_email_demo
Create Date: 2026-12-09
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0009_messages_interviews"
down_revision: Union[str, Sequence[str], None] = "0008_application_email_demo"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("job_applications") as batch:
        batch.add_column(sa.Column("interview_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("interview_mode", sa.String(20), nullable=True))
        batch.add_column(sa.Column("interview_place", sa.String(500), nullable=True))
        batch.add_column(sa.Column("interviewer_name", sa.String(255), nullable=True))
        batch.add_column(sa.Column("interviewer_email", sa.String(255), nullable=True))

    op.create_table(
        "inbox_messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("application_id", sa.Integer(), nullable=True),
        sa.Column("direction", sa.String(3), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("sender_name", sa.String(255), nullable=True),
        sa.Column("sender_email", sa.String(255), nullable=True),
        sa.Column("recipient_email", sa.String(255), nullable=True),
        sa.Column("subject", sa.String(500), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("emailed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_inbox_messages_user_id", "inbox_messages", ["user_id"])
    op.create_index("ix_inbox_messages_application_id", "inbox_messages", ["application_id"])


def downgrade() -> None:
    op.drop_index("ix_inbox_messages_application_id", table_name="inbox_messages")
    op.drop_index("ix_inbox_messages_user_id", table_name="inbox_messages")
    op.drop_table("inbox_messages")
    with op.batch_alter_table("job_applications") as batch:
        batch.drop_column("interviewer_email")
        batch.drop_column("interviewer_name")
        batch.drop_column("interview_place")
        batch.drop_column("interview_mode")
        batch.drop_column("interview_at")
