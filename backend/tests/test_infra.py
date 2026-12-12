"""Database start-up migrations, notifications, request timing and app start-up.
Files only in tmp_path; Telegram and notify-send are faked."""

import http.client
import io
import logging
import sqlite3
import urllib.error

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlmodel import Session, SQLModel, create_engine, select

from app import db, notify, timing
from app.models import AutomationRun, Job

# conftest replaces these two for every test (no real messages); keep the real ones here
REAL_TELEGRAM = notify._telegram
REAL_DESKTOP = notify._desktop

OLD_JOB_TABLE = """
CREATE TABLE job (
    id INTEGER PRIMARY KEY, raw_post_id INTEGER, email VARCHAR NOT NULL UNIQUE,
    email_domain VARCHAR NOT NULL, author_name VARCHAR, role VARCHAR, company VARCHAR,
    technology VARCHAR, min_years INTEGER, location VARCHAR, status VARCHAR NOT NULL,
    reject_reason VARCHAR, notes VARCHAR, created_at DATETIME NOT NULL
)"""


@pytest.fixture
def file_db(tmp_path, monkeypatch):
    """A real SQLite file, so WAL and the table rebuild behave as on the real database."""
    path = tmp_path / "old.db"
    engine = create_engine(f"sqlite:///{path}")
    db.setup_sqlite(engine)
    monkeypatch.setattr(db, "engine", engine)
    yield path
    engine.dispose()


# ---------- database ----------


def test_sqlite_pragmas(file_db):
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1


def test_old_job_table_is_rebuilt_with_optional_email_and_keeps_every_row(file_db):
    raw = sqlite3.connect(file_db)
    raw.execute(OLD_JOB_TABLE)
    raw.execute(
        "INSERT INTO job (id, email, email_domain, role, company, status, created_at) "
        "VALUES (7, 'hr@acme.com', 'acme.com', 'React Dev', 'Acme Pvt Ltd', 'sent', '2026-12-01 10:00:00')"
    )
    raw.commit()
    raw.close()

    db.create_db_and_tables()

    columns = {c["name"]: c for c in inspect(db.engine).get_columns("job")}
    assert columns["email"]["nullable"] and columns["email_domain"]["nullable"]
    assert {"source", "external_id", "apply_url", "company_key", "posted_at"} <= set(columns)
    indexes = {i["name"] for i in inspect(db.engine).get_indexes("job")}
    assert {"ix_job_status_created_at", "ix_job_source_external_id"} <= indexes
    with Session(db.engine) as session:
        job = session.get(Job, 7)  # same id: drafts and applications still point to it
        assert (job.email, job.role, job.status) == ("hr@acme.com", "React Dev", "sent")
        assert job.company_key == "acme"  # filled in for older jobs
        session.add(Job(source="lever", external_id="x/1", status="apply_manually"))  # no email now OK
        session.commit()
    db.create_db_and_tables()  # running again changes nothing
    with Session(db.engine) as session:
        assert len(session.exec(select(Job)).all()) == 2


def test_old_indexes_are_dropped(file_db):
    db.create_db_and_tables()
    with db.engine.begin() as conn:
        conn.exec_driver_sql("CREATE INDEX ix_application_status ON application (status)")
    db.create_db_and_tables()
    assert "ix_application_status" not in {i["name"] for i in inspect(db.engine).get_indexes("application")}


def test_is_reachable(file_db, monkeypatch):
    assert db.is_reachable() is True
    broken = create_engine("sqlite:////nonexistent-folder/x.db")
    monkeypatch.setattr(db, "engine", broken)
    assert db.is_reachable() is False


# ---------- notifications ----------


class FakeResponse:
    def __init__(self, status):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_telegram_sends_json_and_reports_success(monkeypatch):
    sent = []
    monkeypatch.setattr(notify.settings, "TELEGRAM_BOT_TOKEN", "123:secret")
    monkeypatch.setattr(notify.settings, "TELEGRAM_CHAT_ID", "42")

    def urlopen(request, timeout):
        sent.append(request)
        return FakeResponse(200)

    monkeypatch.setattr(notify.urllib.request, "urlopen", urlopen)
    assert REAL_TELEGRAM("x" * 5000) is True
    assert b'"chat_id": "42"' in sent[0].data
    assert len(sent[0].data) < 4200  # long texts are cut to Telegram's limit


@pytest.mark.parametrize(
    "error",
    [
        urllib.error.URLError("down"),
        TimeoutError(),
        http.client.RemoteDisconnected("bye"),
        urllib.error.HTTPError("https://api.telegram.org/bot123:secret/x", 401, "no", {}, io.BytesIO()),
    ],
)
def test_telegram_failure_never_logs_the_token(monkeypatch, caplog, error):
    monkeypatch.setattr(notify.settings, "TELEGRAM_BOT_TOKEN", "123:secret")

    def urlopen(request, timeout):
        raise error

    monkeypatch.setattr(notify.urllib.request, "urlopen", urlopen)
    with caplog.at_level(logging.WARNING):
        assert REAL_TELEGRAM("hi") is False
    assert "secret" not in caplog.text


def test_desktop_popup(monkeypatch):
    calls = []
    monkeypatch.setattr(notify.shutil, "which", lambda name: "/usr/bin/notify-send")
    monkeypatch.setattr(notify.subprocess, "run", lambda args, **kw: calls.append(args))
    assert REAL_DESKTOP("Title", "Text") is True
    assert calls[0][:2] == ["notify-send", "--app-name=Job Agent"]

    monkeypatch.setattr(notify.shutil, "which", lambda name: None)
    assert REAL_DESKTOP("Title", "Text") is False

    def broken(args, **kw):
        raise OSError("no display")

    monkeypatch.setattr(notify.shutil, "which", lambda name: "/usr/bin/notify-send")
    monkeypatch.setattr(notify.subprocess, "run", broken)
    assert REAL_DESKTOP("Title", "Text") is False


def test_notify_picks_the_channel_and_falls_back_to_the_log(monkeypatch):
    monkeypatch.setattr(notify.settings, "TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setattr(notify.settings, "TELEGRAM_CHAT_ID", "c")
    monkeypatch.setattr(notify, "_telegram", lambda text: True)
    assert notify.notify("a", "b") == "telegram"
    monkeypatch.setattr(notify, "_telegram", lambda text: False)
    assert notify.notify("a", "b") == "log"  # Telegram down: still recorded
    monkeypatch.setattr(notify.settings, "TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setattr(notify.settings, "DESKTOP_NOTIFICATIONS", True)
    monkeypatch.setattr(notify, "_desktop", lambda title, text: True)
    assert notify.notify("a", "b") == "desktop"
    assert [n["channel"] for n in notify.recent] == ["telegram", "log", "desktop"]


# ---------- request timing ----------


def test_slow_requests_are_logged_with_their_query_count(client, monkeypatch, caplog):
    monkeypatch.setattr(timing, "SLOW_REQUEST_MS", -1)
    with caplog.at_level(logging.WARNING):
        response = client.get("/stats")
    assert int(response.headers["X-DB-Queries"]) > 0
    assert "Slow request GET /stats" in caplog.text


def test_count_queries(session):
    with timing.count_queries() as counter:
        session.exec(select(Job)).all()
    assert counter["queries"] >= 1


# ---------- app start-up ----------


def test_startup_creates_tables_and_marks_runs_left_running(engine, session):
    session.add(AutomationRun(trigger="manual"))
    session.commit()
    from app.main import app

    with TestClient(app, base_url="http://localhost") as client:  # runs the lifespan
        assert client.get("/health").status_code == 200
    run = session.exec(select(AutomationRun)).one()
    session.refresh(run)
    assert run.error == "interrupted by restart" and run.ok is False


def test_a_failed_job_table_rebuild_is_rolled_back_and_keeps_the_old_table(file_db):
    raw = sqlite3.connect(file_db)
    raw.execute(OLD_JOB_TABLE)
    raw.execute(
        "INSERT INTO job (id, email, email_domain, status, created_at) "
        "VALUES (7, 'hr@acme.com', 'acme.com', 'sent', '2026-12-01 10:00:00')"
    )
    raw.commit()
    raw.close()
    SQLModel.metadata.create_all(db.engine)  # the other tables, as at startup
    raw = sqlite3.connect(file_db)  # foreign keys are off in a plain connection
    raw.execute("INSERT INTO emaildraft (job_id, version, subject, body, created_at) "
                "VALUES (99, 1, 's', 'b', '2026-12-01 10:00:00')")  # fmt: skip
    raw.commit()
    raw.close()

    with pytest.raises(RuntimeError, match="broke 1 references"):
        db.make_job_email_optional()

    columns = {c["name"]: c for c in inspect(db.engine).get_columns("job")}
    assert not columns["email"]["nullable"]  # still the old table
    assert not inspect(db.engine).has_table("job_new")
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT id, email FROM job").all() == [(7, "hr@acme.com")]
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1  # switched back on
