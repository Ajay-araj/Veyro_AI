"""Database configuration and session management for VEYRO AI."""

from datetime import datetime, timezone
import logging
from pathlib import Path
import shutil
from typing import Generator, Optional

from sqlalchemy import DateTime, create_engine, event, inspect
from sqlalchemy.orm import Session, declarative_base, sessionmaker
from sqlalchemy.types import TypeDecorator

logger = logging.getLogger("veyro.database")

BASE_DIR = Path(__file__).resolve().parent.parent
DATABASE_PATH = BASE_DIR / "veyro_memory.db"
DATABASE_URL = f"sqlite:///{DATABASE_PATH.as_posix()}"

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
)

@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(dbapi_connection, _record) -> None:
    """WAL lets reads continue while a write is in progress, and busy_timeout
    makes a writer wait briefly instead of failing with "database is locked"."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


class UTCDateTime(TypeDecorator):
    """A DateTime column that always holds UTC.

    SQLite has no time zones, so values are stored as naive UTC and come back
    as timezone-aware UTC datetimes. Aware values in another zone are converted
    to UTC on the way in; naive values are assumed to already be UTC.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: Optional[datetime], dialect) -> Optional[datetime]:
        if value is not None and value.tzinfo is not None:
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        return value

    def process_result_value(self, value: Optional[datetime], dialect) -> Optional[datetime]:
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value


MIGRATIONS_DIR = BASE_DIR / "migrations"


def _alembic_config():
    from alembic.config import Config

    config = Config(str(BASE_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    return config


def run_migrations() -> None:
    """Bring the database schema up to date with Alembic.

    This replaces Base.metadata.create_all, which only created missing tables
    and never changed existing ones. Before applying a migration to a database
    that already has data, a copy is saved next to it as
    veyro_memory.db.bak-<timestamp>.
    """
    from alembic import command
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory

    config = _alembic_config()
    head = ScriptDirectory.from_config(config).get_current_head()
    with engine.connect() as conn:
        current = MigrationContext.configure(conn).get_current_revision()
        has_tables = bool(inspect(conn).get_table_names())

    if current == head:
        return

    if has_tables and DATABASE_PATH.exists():
        # Checkpoint WAL so the copy includes every committed write.
        with engine.connect() as conn:
            conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        backup = DATABASE_PATH.with_name(f"{DATABASE_PATH.name}.bak-{stamp}")
        shutil.copy2(DATABASE_PATH, backup)
        logger.info("Backed up database to %s before migrating.", backup.name)

    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "head")
    logger.info("Database migrated from %s to %s.", current or "unversioned", head)


def get_db() -> Generator[Session, None, None]:
    """Yield a SQLAlchemy database session and close it after use."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
