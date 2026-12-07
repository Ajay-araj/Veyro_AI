"""Add a yearly salary range to discovered jobs.

Adzuna returns salary_min and salary_max (yearly, local currency); the other
sources don't, so the columns are nullable.

Revision ID: 0003_job_salary
Revises: 0002_datetime_columns
Create Date: 2026-12-08
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_job_salary"
down_revision: Union[str, Sequence[str], None] = "0002_datetime_columns"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Adding nullable columns needs no table rebuild, so no data is copied.
    op.add_column("discovered_jobs", sa.Column("salary_min", sa.Integer(), nullable=True))
    op.add_column("discovered_jobs", sa.Column("salary_max", sa.Integer(), nullable=True))
    op.add_column("discovered_jobs", sa.Column("salary_currency", sa.String(8), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("discovered_jobs") as batch:
        batch.drop_column("salary_currency")
        batch.drop_column("salary_max")
        batch.drop_column("salary_min")
