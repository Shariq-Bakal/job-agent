"""Database engine and session dependency."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, event, inspect, text
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, SQLModel, create_engine

from app.config import settings

# SQLite + FastAPI: requests may run on different threads than the one that
# opened the connection, so SQLite's same-thread check has to be turned off.
_connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}

engine = create_engine(settings.database_url, connect_args=_connect_args)


def _sqlite_pragmas(dbapi_connection: Any, _record: Any) -> None:
    """Set WAL, synchronous=NORMAL and foreign keys on every new SQLite connection.

    WAL: readers don't block the writer, and a commit appends to a log file.
    synchronous=NORMAL: no disk sync on every commit (still safe from corruption;
    on a power cut you could lose only the last moments of writes).
    Result: a write request went from ~120 ms to a few ms.
    """
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def setup_sqlite(eng: Engine) -> None:
    """Register the pragmas for an SQLite engine (tests call this for their own engine)."""
    if eng.url.get_backend_name() == "sqlite":
        event.listen(eng, "connect", _sqlite_pragmas)


setup_sqlite(engine)


def create_db_and_tables() -> None:
    """Create missing tables, columns and indexes; drop indexes we no longer want."""
    from app import models  # noqa: F401  (registers the tables on SQLModel.metadata)

    if engine.url.get_backend_name() == "sqlite" and engine.url.database not in (None, "", ":memory:"):
        Path(engine.url.database).parent.mkdir(parents=True, exist_ok=True)
    SQLModel.metadata.create_all(engine)
    add_missing_columns()
    create_missing_indexes()
    drop_old_indexes()


def add_missing_columns() -> None:
    """Add columns that models gained after the table was created (a tiny Alembic).

    create_all() never changes an EXISTING table, so a new model field (e.g.
    Application.message_id) is added here. New fields must be optional (nullable).
    """
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            if not inspector.has_table(table.name):
                continue
            existing = {col["name"] for col in inspector.get_columns(table.name)}
            for col in table.columns:
                if col.name not in existing:
                    col_type = col.type.compile(dialect=engine.dialect)
                    conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {col_type}'))


def create_missing_indexes() -> None:
    """Create indexes added to a model after its table existed (create_all() skips them)."""
    for table in SQLModel.metadata.sorted_tables:
        for index in table.indexes:
            index.create(engine, checkfirst=True)


# Indexes that measurements showed were useless or harmful, or that a better one replaced.
OLD_INDEXES = [
    "ix_application_status",  # Part F: made SQLite skip the better sent_at index
    "ix_application_follow_up_sent_at",  # replaced by ix_application_followup_due
]


def drop_old_indexes() -> None:
    """Drop indexes listed in OLD_INDEXES."""
    with engine.begin() as conn:
        for name in OLD_INDEXES:
            conn.execute(text(f"DROP INDEX IF EXISTS {name}"))


def new_session() -> Session:
    """A session for code outside a request (reads `engine` each time, so tests can swap it)."""
    return Session(engine)


def is_reachable() -> bool:
    """True if the database answers a trivial query (for GET /health)."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError:
        return False


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request, closed afterwards."""
    with new_session() as session:
        yield session
