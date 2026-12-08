"""Copy the local SQLite database (veyro_memory.db) into Postgres/Supabase.

Usage, from backend/ with DATABASE_URL in .env pointing at the new database:

    venv\\Scripts\\python.exe scripts\\copy_sqlite_to_postgres.py

It creates the schema in the target with the Alembic migrations, copies every
table (users, resumes, chats, applications, the knowledge index and so on),
then moves each id sequence past the copied ids. It refuses to run if the
target already holds data, so it can't overwrite or duplicate anything.
Uploaded PDF files stay in backend/uploads/; only database rows are copied.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine, func, select, text  # noqa: E402

from app.database import DATABASE_PATH, DATABASE_URL, IS_SQLITE, engine, run_migrations  # noqa: E402
from app.models import Base  # noqa: E402

# Parents before children, so foreign keys always point at copied rows.
TABLE_ORDER = (
    "users",
    "resumes",
    "user_memories",
    "job_descriptions",
    "learning_resources",
    "discovered_jobs",
    "job_applications",
    "user_profile",
    "conversations",
    "conversation_messages",
    "knowledge_chunks",
)
BATCH = 500


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", default=str(DATABASE_PATH), help="SQLite file to copy from")
    args = parser.parse_args()

    if IS_SQLITE:
        print("DATABASE_URL in backend/.env must point at Postgres (Supabase) first.")
        return 1
    source_path = Path(args.source)
    if not source_path.exists():
        print(f"Source database not found: {source_path}")
        return 1

    source = create_engine(f"sqlite:///{source_path.as_posix()}")
    with source.connect() as conn:
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    if version != "0007_knowledge_chunks":
        print(f"Source is at migration {version}; start the app once locally so it upgrades, then retry.")
        return 1

    print(f"Target: {engine.url.render_as_string(hide_password=True)}")
    run_migrations()

    tables = {name: Base.metadata.tables[name] for name in TABLE_ORDER}
    with engine.connect() as target:
        for name in TABLE_ORDER:
            if name == "users":
                existing = target.execute(select(func.count()).select_from(tables[name]).where(tables[name].c.id != 1)).scalar()
            else:
                existing = target.execute(select(func.count()).select_from(tables[name])).scalar()
            if existing:
                print(f"Target table {name} already has {existing} row(s); nothing was copied.")
                return 1

    with source.connect() as src, engine.begin() as dst:
        for name in TABLE_ORDER:
            table = tables[name]
            rows = [dict(r._mapping) for r in src.execute(select(table))]
            if name == "users":
                # The migration already created user 1; copy the others.
                dst.execute(table.delete().where(table.c.id == 1))
            for start in range(0, len(rows), BATCH):
                dst.execute(table.insert(), rows[start : start + BATCH])
            if rows:
                # Explicit ids don't advance Postgres sequences; move them past the copied ids.
                dst.execute(
                    text(
                        f"SELECT setval(pg_get_serial_sequence('{name}', 'id'), "
                        f"(SELECT COALESCE(MAX(id), 1) FROM {name}))"
                    )
                )
            print(f"  {name}: {len(rows)} row(s)")

    print("Done. Start the backend with this DATABASE_URL and check your chats and resumes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
