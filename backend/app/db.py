"""Database engine and session dependency."""
from collections.abc import Iterator

from sqlmodel import Session, SQLModel, create_engine

from app.config import settings

# SQLite + FastAPI: requests may run on different threads than the one that
# opened the connection, so SQLite's same-thread check has to be turned off.
_connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}

engine = create_engine(settings.database_url, connect_args=_connect_args)


def create_db_and_tables() -> None:
    # Import models so their tables are registered on SQLModel.metadata.
    from app import models  # noqa: F401

    SQLModel.metadata.create_all(engine)


def new_session() -> Session:
    """A session for code that runs outside a request (background tasks).
    Reads the module-level `engine` each time, so tests can swap it."""
    return Session(engine)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request, closed afterwards."""
    with new_session() as session:
        yield session
