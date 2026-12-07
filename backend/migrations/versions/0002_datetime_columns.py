"""Store dates as DateTime instead of free-form strings.

Before this, created_at / posted_at / retrieved_at held whatever text a job
board sent ("2026-12-04T16:53:08", "...+00:00", "...Z"), so they could not be
sorted or compared in SQL. Each value is parsed, converted to UTC and rewritten
in SQLAlchemy's SQLite DateTime format, then the column type is changed.
A value that can't be parsed becomes NULL where the column allows it, and the
migration time where it doesn't.

Revision ID: 0002_datetime_columns
Revises: 0001_baseline
Create Date: 2026-12-07
"""

from datetime import datetime, timezone
from typing import Optional, Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_datetime_columns"
down_revision: Union[str, Sequence[str], None] = "0001_baseline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (table, column, nullable)
DATE_COLUMNS = (
    ("job_descriptions", "created_at", False),
    ("learning_resources", "created_at", False),
    ("discovered_jobs", "posted_at", True),
    ("discovered_jobs", "retrieved_at", False),
)

# The text format SQLAlchemy's DateTime type uses on SQLite.
SQLITE_DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S.%f"


def _to_utc_naive(value: Optional[str]) -> Optional[datetime]:
    if not value or not str(value).strip():
        return None
    text = str(value).strip().replace("Z", "+00:00")
    for parse in (datetime.fromisoformat, lambda s: datetime.strptime(s, SQLITE_DATETIME_FORMAT)):
        try:
            parsed = parse(text)
            break
        except ValueError:
            continue
    else:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _convert_columns(new_type, format_value) -> None:
    """Replace each date column with one of new_type holding format_value(parsed).

    Changing a column's type in place makes SQLite's batch rebuild copy the
    data with CAST(... AS DATETIME), which turns "2026-12-04 16:53:08" into the
    number 2026. So each column is rebuilt by hand instead: add a new column,
    copy converted values into it from Python, drop the old one, rename.
    """
    bind = op.get_bind()
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    for table, column, nullable in DATE_COLUMNS:
        temp = f"{column}_converted"
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column(temp, new_type, nullable=True))

        rows = bind.execute(sa.text(f"SELECT id, {column} FROM {table}")).fetchall()
        for row_id, raw in rows:
            parsed = _to_utc_naive(raw)
            if parsed is None and not nullable:
                parsed = now
            bind.execute(
                sa.text(f"UPDATE {table} SET {temp} = :value WHERE id = :id"),
                {"value": format_value(parsed) if parsed else None, "id": row_id},
            )

        with op.batch_alter_table(table) as batch:
            batch.drop_column(column)
        with op.batch_alter_table(table) as batch:
            batch.alter_column(
                temp,
                new_column_name=column,
                existing_type=new_type,
                nullable=nullable,
            )


def upgrade() -> None:
    _convert_columns(sa.DateTime(), lambda d: d.strftime(SQLITE_DATETIME_FORMAT))
    # Lets the stale-job cleanup filter by date in SQL.
    op.create_index("ix_discovered_jobs_posted_at", "discovered_jobs", ["posted_at"])


def downgrade() -> None:
    op.drop_index("ix_discovered_jobs_posted_at", table_name="discovered_jobs")
    _convert_columns(sa.String(64), lambda d: d.replace(tzinfo=timezone.utc).isoformat())
