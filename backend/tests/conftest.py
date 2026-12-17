import os

# Point the app at an in-memory DB *before* importing it, so nothing in the
# test run can touch the real database file.
os.environ["JOB_AGENT_ENV_FILE"] = ""  # never read backend/.env: no real keys, no personal filters
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["DRY_RUN"] = "true"
os.environ["RUN_SCHEDULER"] = "false"  # no background scheduler inside tests
os.environ["AUTO_SEND"] = "false"

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app import db, models, notify  # noqa: F401  (models registers the tables)
from app.main import app


@pytest.fixture
def engine(monkeypatch):
    # A fresh, empty in-memory database for every test.
    # StaticPool keeps one connection open, otherwise each new connection
    # to "sqlite://" would get its own separate, empty database.
    test_engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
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


@pytest.fixture(autouse=True)
def fresh_llm_clients(monkeypatch):
    """No API client (or key) cached by one test may leak into the next."""
    from app import llm

    monkeypatch.setattr(llm, "_clients", {})


@pytest.fixture(autouse=True)
def notifications(monkeypatch):
    """Every test: no real Telegram message, no desktop popup. Returns what WOULD be sent."""
    sent = []
    monkeypatch.setattr(notify.settings, "TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setattr(notify.settings, "DESKTOP_NOTIFICATIONS", False)
    monkeypatch.setattr(notify, "_telegram", lambda text: pytest.fail("real Telegram call"))
    monkeypatch.setattr(notify, "_desktop", lambda title, text: pytest.fail("real desktop popup"))
    notify.recent.clear()
    original = notify.notify

    def record(title, text):
        sent.append((title, text))
        return original(title, text)

    monkeypatch.setattr(notify, "notify", record)
    return sent


@pytest.fixture(autouse=True)
def fake_dns(monkeypatch):
    """No real DNS in tests: every domain has an MX record unless a test says otherwise.
    Returns a dict to fill: {"bad.example": "nxdomain" | "noanswer" | "timeout" | "null-mx"}."""
    from types import SimpleNamespace

    import dns.exception
    import dns.resolver

    from app import mailer

    answers: dict[str, str] = {}

    def resolve(domain, rdtype, lifetime=None):
        kind = answers.get(domain)
        if kind == "nxdomain":
            raise dns.resolver.NXDOMAIN()
        if kind == "noanswer":
            raise dns.resolver.NoAnswer()
        if kind == "timeout":
            raise dns.exception.Timeout()
        exchange = "." if kind == "null-mx" else f"mx.{domain}."
        return [SimpleNamespace(exchange=exchange)]

    monkeypatch.setattr(dns.resolver, "resolve", resolve)
    monkeypatch.setattr(mailer, "_mx_cache", {})
    return answers


@pytest.fixture(autouse=True)
def no_internet(monkeypatch):
    """Every test: a real internet connection (LinkedIn, Groq, Gmail, a job website) fails
    the test at once. Only this machine (localhost) may be reached."""
    import socket

    real_connect = socket.socket.connect

    def connect(sock, address):
        host = address[0] if isinstance(address, tuple) else address
        if isinstance(host, str) and (host in ("localhost", "::1") or host.startswith(("127.", "/"))):
            return real_connect(sock, address)
        pytest.fail(f"a test tried to reach the internet: {address}")

    monkeypatch.setattr(socket.socket, "connect", connect)


@pytest.fixture(autouse=True)
def screen_found(monkeypatch):
    """Every test: pretend the browser has a screen (no real DISPLAY check, no Xvfb).
    tests/test_display.py tests the real check."""
    from app import display

    monkeypatch.setattr(display, "ensure_display", lambda env=None: "existing")
