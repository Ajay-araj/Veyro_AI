"""Database configuration and session management for VEYRO AI."""

from datetime import datetime, timezone
import logging
from pathlib import Path
import shutil
from typing import Generator, Optional

from fastapi import Depends, Request
from sqlalchemy import DateTime, create_engine, event, inspect
from sqlalchemy.orm import Session, declarative_base, sessionmaker, with_loader_criteria
from sqlalchemy.types import TypeDecorator

from app.env import env_value

logger = logging.getLogger("veyro.database")

BASE_DIR = Path(__file__).resolve().parent.parent
DATABASE_PATH = BASE_DIR / "veyro_memory.db"


def _database_url() -> str:
    """DATABASE_URL from .env (Supabase/Postgres), else the local SQLite file."""
    url = env_value("DATABASE_URL")
    if not url:
        return f"sqlite:///{DATABASE_PATH.as_posix()}"
    # Supabase and most hosts hand out postgres:// or postgresql:// URLs; use psycopg 3.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


DATABASE_URL = _database_url()
IS_SQLITE = DATABASE_URL.startswith("sqlite")

if IS_SQLITE:
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _record) -> None:
        """WAL lets reads continue while a write is in progress, and busy_timeout
        makes a writer wait briefly instead of failing with "database is locked"."""
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()
else:
    engine = create_engine(
        DATABASE_URL,
        pool_pre_ping=True,  # hosted Postgres drops idle connections
        pool_size=5,
        max_overflow=5,
        # Supabase's transaction pooler (port 6543) can't keep prepared statements.
        # connect_timeout: fail with a clear error instead of hanging forever when
        # the database can't be reached (a wrong DATABASE_URL, a blocked network).
        connect_args={"prepare_threshold": None, "connect_timeout": 15},
    )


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
    where = "local SQLite" if IS_SQLITE else f"Postgres at {engine.url.host}:{engine.url.port}"
    logger.info("Connecting to the database (%s)...", where)
    try:
        with engine.connect() as conn:
            current = MigrationContext.configure(conn).get_current_revision()
            has_tables = bool(inspect(conn).get_table_names())
    except Exception as exc:
        logger.error(
            "Could not connect to the database (%s): %s. Check DATABASE_URL.",
            where,
            str(exc).splitlines()[0] if str(exc) else type(exc).__name__,
        )
        raise
    logger.info("Database connected (schema version %s).", current or "none")

    if current == head:
        return

    if IS_SQLITE and has_tables and DATABASE_PATH.exists():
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


# ---------------------------------------------------------------------------
# Per-user data scoping
#
# Every table holding a user's own data has a user_id column (OwnedMixin in
# app.models). A session is bound to one user with bind_user(); from then on
# every ORM query on an owned table is filtered to that user, and new owned
# rows are stamped with that user's id. A session with no user that touches an
# owned table raises instead of returning everyone's rows, except sessions
# marked with allow_all_users() for startup maintenance.
# ---------------------------------------------------------------------------

LOCAL_USER_ID = 1  # the built-in user until sign-in exists


class UserScopeError(RuntimeError):
    """Raised when owned data is touched without a user bound to the session."""


def bind_user(db: Session, user_id: int) -> Session:
    db.info["user_id"] = int(user_id)
    return db


def allow_all_users(db: Session) -> Session:
    """Mark a maintenance session (startup sync, purges) that may see every user's rows."""
    db.info["all_users"] = True
    return db


def session_user_id(db: Session) -> int:
    user_id = db.info.get("user_id")
    if user_id is None:
        raise UserScopeError("No user is bound to this database session.")
    return user_id


def _owned_classes():
    from app.models import OwnedMixin

    return OwnedMixin


_OWNED_TABLE_NAMES: set = set()


def _owned_table_names() -> set:
    if not _OWNED_TABLE_NAMES:
        owned = _owned_classes()
        for mapper in Base.registry.mappers:
            if issubclass(mapper.class_, owned):
                _OWNED_TABLE_NAMES.add(mapper.local_table.name)
    return _OWNED_TABLE_NAMES


def _touches_owned_table(statement) -> bool:
    from sqlalchemy.sql.util import find_tables

    names = _owned_table_names()
    tables = find_tables(statement, include_aliases=True, include_joins=True, check_columns=True)
    return any(getattr(t, "name", None) in names for t in tables)


@event.listens_for(Session, "do_orm_execute")
def _scope_to_user(state) -> None:
    if state.session.info.get("all_users"):
        return
    if not (state.is_select or state.is_update or state.is_delete):
        return
    user_id = state.session.info.get("user_id")
    if user_id is None:
        if _touches_owned_table(state.statement):
            raise UserScopeError("Owned data was queried without a user bound to the session.")
        return
    # Always attach the filter: it also reaches owned tables inside subqueries,
    # such as the one Query.count() wraps the query in.
    state.statement = state.statement.options(
        with_loader_criteria(
            _owned_classes(), lambda cls: cls.user_id == user_id, include_aliases=True
        )
    )


@event.listens_for(Session, "before_flush")
def _stamp_owner(session: Session, _context, _instances) -> None:
    owned = _owned_classes()
    for obj in session.new:
        if not isinstance(obj, owned):
            continue
        user_id = session.info.get("user_id")
        if obj.user_id is None:
            if user_id is None:
                raise UserScopeError(f"Cannot save {type(obj).__name__} without a user.")
            obj.user_id = user_id
        elif user_id is not None and obj.user_id != user_id and not session.info.get("all_users"):
            raise UserScopeError("Cannot save a row owned by another user.")


def get_current_user_id(request: Request) -> int:
    """The signed-in user (see app.auth), or the local user when sign-in is off.

    FastAPI caches this per request, so the token is checked once even when
    several dependencies need the user.
    """
    from app.auth import resolve_user_id

    return resolve_user_id(request)


def get_db(user_id: int = Depends(get_current_user_id)) -> Generator[Session, None, None]:
    """Yield a database session bound to the current user and close it after use."""
    db = bind_user(SessionLocal(), user_id)
    try:
        yield db
    finally:
        db.close()


def user_session(user_id: int, bind=None) -> Session:
    """A new session for background work on behalf of one user."""
    db = Session(bind=bind) if bind is not None else SessionLocal()
    return bind_user(db, user_id)
