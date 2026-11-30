import os

# Point the app at an in-memory DB *before* importing it, so nothing in the
# test run can touch the real job_agent.db file.
os.environ["DATABASE_URL"] = "sqlite://"

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app import models  # noqa: F401  (registers tables)
from app.db import get_session
from app.main import app


@pytest.fixture
def session():
    # A fresh, empty in-memory database for every test.
    # StaticPool keeps one connection open, otherwise each new connection
    # to "sqlite://" would get its own separate, empty database.
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


@pytest.fixture
def client(session):
    app.dependency_overrides[get_session] = lambda: session
    yield TestClient(app)
    app.dependency_overrides.clear()
