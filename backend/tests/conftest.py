import os

# Point the app at an in-memory DB *before* importing it, so nothing in the
# test run can touch the real database file.
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["DRY_RUN"] = "true"

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app import db, models  # noqa: F401  (models registers the tables)
from app.main import app


@pytest.fixture
def engine(monkeypatch):
    # A fresh, empty in-memory database for every test.
    # StaticPool keeps one connection open, otherwise each new connection
    # to "sqlite://" would get its own separate, empty database.
    test_engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(test_engine)
    # Swap the app's engine: routes (get_session) AND background tasks
    # (new_session) now both use the test database.
    monkeypatch.setattr(db, "engine", test_engine)
    yield test_engine
    test_engine.dispose()


@pytest.fixture
def session(engine):
    with Session(engine) as s:
        yield s


@pytest.fixture
def client(engine):
    # Like the real frontend: Host localhost + the X-Job-Agent header.
    return TestClient(app, base_url="http://localhost", headers={"X-Job-Agent": "1"})
