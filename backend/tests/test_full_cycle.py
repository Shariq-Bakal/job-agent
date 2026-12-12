"""One full cycle per job source, through the real code:

find (fake website / fake LinkedIn page / fake Gmail alert) -> filters -> Job
-> AI draft V1 + review V2 (fake AIs) -> auto-send gate -> DRY-RUN send
-> follow-up 5 days later (DRY-RUN) -> recruiter's reply read from a fake inbox -> answer.

Safety: a database file in a temp folder, DRY_RUN=true, and every outside service faked.
Nothing here can reach LinkedIn, Groq, Gmail, Telegram or a job website.
"""

import copy
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine, func, select

from app import agent, automation, db, llm, scraper, sources
from app.models import Application, ApplicationStatus, AutomationRun, Job, JobStatus, Reply
from app.sources import alerts, boards, common
from app.sources.common import Fetcher
from tests.fakes import CLASSIFY_OK, PROFILE, REVIEW_OK, WRITE_OK, install_llm
from tests.test_inbox import ANSWER, INTERVIEW, FakeIMAP, email
from tests.test_mailer import FakeSMTP, factory
from tests.test_sources_alerts import NAUKRI_HTML, ReadOnlyInbox, alert_email

DATA = Path(__file__).parent / "data" / "sources"
ASKS_FOR_CV = " Interested candidates can send their CV to careers@acmesoft.in"


@pytest.fixture
def world(engine, monkeypatch, tmp_path):
    """Runs after conftest's in-memory `engine` (used by `client`) and replaces it with
    a real SQLite FILE in a temp folder (like a copy of the live database), DRY_RUN on."""
    engine = create_engine(
        f"sqlite:///{tmp_path / 'job_agent_copy.db'}", connect_args={"check_same_thread": False}
    )
    # a throwaway file: skip the disk syncs that make every commit slow
    event.listen(engine, "connect", lambda conn, _: conn.execute("PRAGMA synchronous=OFF"))
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(db, "engine", engine)
    pdf = tmp_path / "resume.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    for key, value in dict(
        DRY_RUN=True,
        AUTO_SEND=True,
        GMAIL_ADDRESS="me@gmail.com",
        GMAIL_APP_PASSWORD="app-pass",  # only for the FAKE inbox
        RESUME_PATH=str(pdf),
        MIN_DELAY_SECONDS=0,
        MAX_DELAY_SECONDS=0,
    ).items():
        monkeypatch.setattr(automation.settings, key, value)
    monkeypatch.setattr(common, "MAX_AGE_DAYS", 100_000)  # saved jobs get older every day
    monkeypatch.setattr(agent, "load_profile", lambda: PROFILE)
    monkeypatch.setattr(llm, "model_name", lambda role: f"{role}-model")

    def fake_ai(role, system, user, **kwargs):
        if "You label replies" in system:
            return INTERVIEW
        if "short, polite answer" in system:
            return ANSWER
        if "is_real_job_post" in system:
            return CLASSIFY_OK
        return REVIEW_OK if role == "reviewer" else WRITE_OK

    install_llm(monkeypatch, fake_ai)
    with Session(engine) as session:
        yield session
    engine.dispose()


def fake_web(routes: dict[str, object]) -> Fetcher:
    """Each website host answers with its saved, real-looking JSON."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        return httpx.Response(200, json=routes[request.url.host])

    return Fetcher(httpx.Client(transport=httpx.MockTransport(handler)), pause=(0, 0))


def cycle(imap_messages=()):
    """One automatic cycle (draft -> replies -> send) with fake Gmail."""
    deps = automation.Deps(
        smtp_factory=factory(),
        wait=lambda seconds: None,
        imap_factory=lambda host: FakeIMAP(list(imap_messages)),
    )
    run_id = automation.run_cycle("test", deps, steps=automation.CYCLE_STEPS)
    assert run_id is not None


def email_journey(session: Session, job: Job, client) -> None:
    """Everything after a job with a recruiter email was saved."""
    assert job.status == JobStatus.new and job.email == "careers@acmesoft.in"

    # 1. draft + review + gate + dry-run send, in one automatic cycle
    cycle()
    session.expire_all()
    app = session.exec(select(Application).where(Application.job_id == job.id)).one()
    assert app.status == ApplicationStatus.dry_run and app.message_id
    # DRY_RUN keeps the job "approved" so it is really sent once DRY_RUN=false
    assert session.get(Job, job.id).status == JobStatus.approved
    assert FakeSMTP.instances == []  # DRY_RUN: Gmail never touched

    # 2. no answer for 5 days -> one follow-up in the same thread
    app.follow_up_on = datetime.now(UTC) - timedelta(minutes=1)
    session.add(app)
    session.commit()
    cycle()
    session.expire_all()
    app = session.get(Application, app.id)
    assert app.follow_up_sent_at is not None and app.follow_up_message_id
    cycle()  # never a second follow-up
    session.expire_all()
    assert session.get(Application, app.id).follow_up_sent_at == app.follow_up_sent_at
    assert len(session.exec(select(Application)).all()) == 1  # the job was not "sent" again

    # 3. the recruiter answers the follow-up -> labelled, job moves to "interview", answer drafted
    reply = email(
        "HR <careers@acmesoft.in>", "Re: application", "Can we talk tomorrow?", "<r1@acmesoft.in>",
        in_reply_to=app.follow_up_message_id, references=f"{app.message_id} {app.follow_up_message_id}",
    )  # fmt: skip
    cycle([reply])
    session.expire_all()
    saved = session.exec(select(Reply)).one()
    assert saved.label == "interview" and saved.draft_body
    assert session.get(Application, app.id).status == ApplicationStatus.interview
    assert session.get(Job, job.id).status == JobStatus.interview

    # 4. you click Send on the answer: DRY_RUN only logs it
    r = client.post(f"/replies/{saved.id}/send")
    assert r.status_code == 200 and r.json()["reply"]["draft_status"] == "dry_run"


def test_linkedin_post(world, client):
    post = {
        "author": "Asha Rao",
        "headline": "Talent Partner at Acme Soft",
        "post_url": "https://www.linkedin.com/feed/update/urn:li:activity:7/",
        "text": "We are hiring a React Developer at Acme Soft (1-3 years, Remote)." + ASKS_FOR_CV,
    }
    assert scraper.save_posts(world, [post])["jobs_created"] == 1
    job = world.exec(select(Job)).one()
    assert job.source == "linkedin"
    email_journey(world, job, client)


def test_company_career_page_with_a_recruiter_email(world, client, monkeypatch):
    saved = json.loads((DATA / "greenhouse.json").read_text())
    job_data = copy.deepcopy(saved["jobs"][0])
    job_data.update(
        id=901,
        title="Full Stack Developer (React / Node.js)",
        location={"name": "Bengaluru, India"},
        content="&lt;p&gt;Build our web app with React and Node.js. 1-3 years.&lt;/p&gt;" + ASKS_FOR_CV,
        absolute_url="https://boards.greenhouse.io/acmesoft/jobs/901",
        first_published=datetime.now(UTC).isoformat(),
    )
    acme = {"name": "Acme Soft", "board": "acmesoft", "country": "India"}
    monkeypatch.setattr(
        boards, "load_boards", lambda path=None: {"greenhouse": [acme], "lever": [], "ashby": []}
    )
    fetcher = fake_web({"boards-api.greenhouse.io": {"jobs": [job_data, saved["jobs"][1]]}})
    result = sources.run_group("boards", only=["greenhouse"], fetcher=fetcher)
    assert result["greenhouse"]["emailed"] == 1, result
    job = world.exec(select(Job).where(Job.email.is_not(None))).one()
    assert job.source == "greenhouse" and job.raw_post_id
    email_journey(world, job, client)


def test_remote_job_board_with_a_recruiter_email(world, client):
    saved = json.loads((DATA / "himalayas.json").read_text())
    fits = saved["jobs"][2]  # the other two ask for 5+ and 6+ years: filtered out
    job_data = dict(fits, description=fits["description"] + f"<p>{ASKS_FOR_CV}</p>")
    job_data["pubDate"] = str(int(datetime.now(UTC).timestamp()))
    fetcher = fake_web({"himalayas.app": dict(saved, jobs=[job_data])})
    result = sources.run_group("remote", only=["himalayas"], fetcher=fetcher)
    assert result["himalayas"]["emailed"] == 1, result
    job = world.exec(select(Job).where(Job.email.is_not(None))).one()
    assert job.source == "himalayas"
    email_journey(world, job, client)


def test_job_alert_email_goes_to_apply_manually(world, client, monkeypatch):
    """Alert emails never contain a recruiter address: the cycle is find -> filter ->
    "Apply manually" list, with the link to apply on the website."""
    box = ReadOnlyInbox([alert_email("Naukri <jobalert@naukri.com>", NAUKRI_HTML, "<nk-1@x>")])
    monkeypatch.setattr(alerts, "imap_factory", lambda host: box)
    result = sources.run_group("alerts", only=["job_alerts"])
    assert result["job_alerts"]["apply_manually"] == 1  # the 6-9 years job was filtered out
    job = world.exec(select(Job).where(Job.status == JobStatus.apply_manually)).one()
    assert job.apply_url and job.email is None

    listed = client.get("/jobs", params={"status": "apply_manually"}).json()
    assert [j["id"] for j in listed["items"]] == [job.id]
    cycle()  # the automatic cycle never drafts or emails it
    world.expire_all()
    assert world.get(Job, job.id).status == JobStatus.apply_manually
    assert world.exec(select(Application)).all() == []


LIVE_DB = Path(__file__).resolve().parents[1] / "job_agent.db"


@pytest.mark.skipif(not LIVE_DB.exists(), reason="no live database on this machine")
def test_a_cycle_on_a_copy_of_the_live_database(world, client, monkeypatch, tmp_path):
    """Your real data, copied into a temp folder: upgrade it, open the Dashboard, run one cycle.
    The live file is only READ (SQLite backup API, safe while the app runs)."""
    copy_path = tmp_path / "live_copy.db"
    source = sqlite3.connect(f"file:{LIVE_DB}?mode=ro", uri=True)
    target = sqlite3.connect(copy_path)
    source.backup(target)
    source.close(), target.close()

    engine = create_engine(f"sqlite:///{copy_path}", connect_args={"check_same_thread": False})
    event.listen(engine, "connect", lambda conn, _: conn.execute("PRAGMA synchronous=OFF"))
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(automation.settings, "MAX_DRAFTS_PER_RUN", 2)
    db.create_db_and_tables()  # the same upgrade the app does at startup

    with Session(engine) as session:
        jobs_before = session.exec(select(func.count()).select_from(Job)).one()
    for path in (
        "/stats",
        "/jobs",
        "/jobs?status=apply_manually&days=14",
        "/replies",
        "/automation",
        "/applications",
        "/sources/last-runs",
        "/usage",
    ):
        assert client.get(path).status_code == 200, path

    cycle()
    with Session(engine) as session:
        run = session.exec(select(AutomationRun).order_by(AutomationRun.id.desc())).first()
        assert run.trigger == "test" and run.finished_at is not None
        assert session.exec(select(func.count()).select_from(Job)).one() == jobs_before
    assert FakeSMTP.instances == []  # DRY_RUN: nothing was sent
    engine.dispose()
