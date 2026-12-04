"""Database engine and session dependency."""
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import event, inspect, text
from sqlmodel import Session, SQLModel, create_engine

from app.config import settings

# SQLite + FastAPI: requests may run on different threads than the one that
# opened the connection, so SQLite's same-thread check has to be turned off.
_connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}

engine = create_engine(settings.database_url, connect_args=_connect_args)


def _sqlite_pragmas(dbapi_connection, _record) -> None:
    """Runs on every new SQLite connection (Part F).
    WAL: readers don't block the writer, and a commit appends to a log file.
    synchronous=NORMAL: no disk sync on every commit (still safe from corruption;
    on a power cut you could lose only the last moments of writes).
    Result: a write request went from ~120 ms to a few ms."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def setup_sqlite(eng) -> None:
    if eng.url.get_backend_name() == "sqlite":
        event.listen(eng, "connect", _sqlite_pragmas)


setup_sqlite(engine)


def create_db_and_tables() -> None:
    # Import models so their tables are registered on SQLModel.metadata.
    from app import models  # noqa: F401

    if engine.url.get_backend_name() == "sqlite" and engine.url.database not in (None, "", ":memory:"):
        Path(engine.url.database).parent.mkdir(parents=True, exist_ok=True)
    SQLModel.metadata.create_all(engine)
    add_missing_columns()
    create_missing_indexes()
    drop_old_indexes()


def add_missing_columns() -> None:
    """create_all() never changes an EXISTING table. When a model gets a new field (e.g.
    Application.message_id for reply tracking), add the column here so your existing
    database keeps working. New fields must be optional (nullable). A tiny Alembic."""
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
    """create_all() only creates missing TABLES. Indexes added later to a model
    (e.g. in Part F) are created here, so an existing database gets them too."""
    for table in SQLModel.metadata.sorted_tables:
        for index in table.indexes:
            index.create(engine, checkfirst=True)


# Indexes that measurements in Part F showed were useless or harmful.
OLD_INDEXES = ["ix_application_status"]


def drop_old_indexes() -> None:
    with engine.begin() as conn:
        for name in OLD_INDEXES:
            conn.execute(text(f"DROP INDEX IF EXISTS {name}"))


def new_session() -> Session:
    """A session for code that runs outside a request (background tasks).
    Reads the module-level `engine` each time, so tests can swap it."""
    return Session(engine)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request, closed afterwards."""
    with new_session() as session:
        yield session

