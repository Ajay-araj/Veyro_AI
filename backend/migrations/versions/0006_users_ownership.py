"""Add users and give every personal table an owner (user_id).

Existing rows belong to user 1, the built-in local user, so a single-user
install keeps all its data. Job applications become unique per user and URL,
and the profile becomes one row per user.

Revision ID: 0006_users_ownership
Revises: 0005_profile_conversations
Create Date: 2026-12-08
"""

from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0006_users_ownership"
down_revision: Union[str, Sequence[str], None] = "0005_profile_conversations"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OWNED_TABLES = (
    "user_memories",
    "resumes",
    "job_descriptions",
    "learning_resources",
    "job_applications",
    "user_profile",
    "conversations",
    "conversation_messages",
)

# Lets batch mode on SQLite name (and so drop) the unnamed UNIQUE(source_url).
_NAMING = {"uq": "uq_%(table_name)s_%(column_0_name)s"}


def upgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"

    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(320), nullable=True, unique=True),
        sa.Column("name", sa.String(120), nullable=True),
        sa.Column("auth_subject", sa.String(255), nullable=True, unique=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    users = sa.table("users", sa.column("id", sa.Integer), sa.column("created_at", sa.DateTime))
    op.bulk_insert(
        users, [{"id": 1, "created_at": datetime.now(timezone.utc).replace(tzinfo=None)}]
    )
    if is_postgres:
        # An explicit id doesn't advance the serial sequence; move it past 1.
        op.execute("SELECT setval(pg_get_serial_sequence('users', 'id'), (SELECT MAX(id) FROM users))")

    for table in OWNED_TABLES:
        with op.batch_alter_table(table, naming_convention=_NAMING) as batch:
            # server_default fills existing rows with the local user, then is removed
            # so new rows must name their owner.
            batch.add_column(sa.Column("user_id", sa.Integer(), nullable=False, server_default="1"))
        with op.batch_alter_table(table, naming_convention=_NAMING) as batch:
            batch.alter_column("user_id", server_default=None)
            batch.create_foreign_key(
                f"fk_{table}_user_id", "users", ["user_id"], ["id"], ondelete="CASCADE"
            )
            batch.create_index(f"ix_{table}_user_id", ["user_id"])

    with op.batch_alter_table("job_applications", naming_convention=_NAMING) as batch:
        batch.drop_constraint(
            "job_applications_source_url_key" if is_postgres else "uq_job_applications_source_url",
            type_="unique",
        )
        batch.create_unique_constraint("uq_job_applications_user_url", ["user_id", "source_url"])

    with op.batch_alter_table("user_profile", naming_convention=_NAMING) as batch:
        batch.create_unique_constraint("uq_user_profile_user", ["user_id"])


def downgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"
    with op.batch_alter_table("user_profile", naming_convention=_NAMING) as batch:
        batch.drop_constraint("uq_user_profile_user", type_="unique")
    with op.batch_alter_table("job_applications", naming_convention=_NAMING) as batch:
        batch.drop_constraint("uq_job_applications_user_url", type_="unique")
        batch.create_unique_constraint(
            "job_applications_source_url_key" if is_postgres else "uq_job_applications_source_url",
            ["source_url"],
        )
    for table in reversed(OWNED_TABLES):
        with op.batch_alter_table(table, naming_convention=_NAMING) as batch:
            batch.drop_index(f"ix_{table}_user_id")
            batch.drop_constraint(f"fk_{table}_user_id", type_="foreignkey")
            batch.drop_column("user_id")
    op.drop_table("users")
