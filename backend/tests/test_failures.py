"""Failure tests: what the app does when the outside world goes wrong. Network timeouts,
broken website answers, Gmail login errors and sending limits. Everything is faked."""

import itertools
import random
import smtplib
import threading
from datetime import date, timedelta
from types import SimpleNamespace

import httpx
import pytest
from sqlmodel import select

from app import agent, automation, inbox, llm, mailer, sources
from app.models import Application, ApplicationStatus, AppState, Job, JobStatus
from app.routes import replies as replies_route
from app.sources import remote
from app.sources.common import Fetcher, RobotsBlockedError
from tests.test_followup import profile, run, sent_app, sent_messages  # noqa: F401  (profile = fixture)
from tests.test_inbox import make_reply, setup  # noqa: F401  (setup = fixture)
from tests.test_mailer import FakeSMTP, cfg, factory  # noqa: F401  (cfg = fixture)


def fake_web(answer):
    """A Fetcher whose websites answer with answer(request); robots.txt allows everything."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        return answer(request)

    return Fetcher(httpx.Client(transport=httpx.MockTransport(handler)), pause=(0, 0))


def timeout(request):
    raise httpx.ReadTimeout("timed out", request=request)


# ---------- job websites ----------


@pytest.mark.parametrize(
    ("name", "answer", "error"),
    [
        ("remoteok", lambda r: httpx.Response(200, text="<html>Cloudflare check</html>"), "JSONDecodeError"),
        ("jobicy", lambda r: httpx.Response(200, json={"unexpected": "shape"}), None),
        ("weworkremotely", lambda r: httpx.Response(200, text="<rss><channel><item>"), "ParseError"),
        ("himalayas", timeout, "ReadTimeout"),
        ("jobicy", lambda r: httpx.Response(429, text="slow down"), "HTTPStatusError"),
    ],
)
def test_a_broken_or_slow_website_is_recorded_not_fatal(name, answer, error, session, notifications):
    results = sources.run_group("remote", only=[name], fetcher=fake_web(answer))
    if error:
        assert error in results[name]["error"]
    else:  # a reply without jobs in it is just "nothing found"
        assert results[name]["new"] == 0 if "new" in results[name] else "error" not in results[name]
    assert session.exec(select(Job)).all() == []
    assert session.get(AppState, sources.LAST_RUN_KEY + name) is not None  # the Dashboard shows it
    assert notifications == []  # no "new jobs" message for an empty run


def test_unreachable_robots_txt_means_do_not_scrape():
    def handler(request):
        raise httpx.ConnectError("no route", request=request)

    f = Fetcher(httpx.Client(transport=httpx.MockTransport(handler)), pause=(0, 0))
    with pytest.raises(RobotsBlockedError, match="unreachable"):
        remote.remoteok(f)


def test_robots_txt_server_error_means_do_not_scrape():
    def handler(request):
        return httpx.Response(503)

    f = Fetcher(httpx.Client(transport=httpx.MockTransport(handler)), pause=(0, 0))
    with pytest.raises(RobotsBlockedError, match="503"):
        f.get("https://example.com/jobs")


def test_a_group_that_is_already_running_is_skipped():
    lock = sources._locks["remote"]
    lock.acquire()
    try:
        assert sources.run_group("remote", fetcher=fake_web(timeout)) == {}
    finally:
        lock.release()


def test_an_unknown_group_is_a_clear_error():
    with pytest.raises(ValueError, match="unknown source group"):
        sources.sources_of("nope")


# ---------- Gmail during follow-ups ----------


def test_followups_stop_after_3_network_timeouts_in_a_row(session, cfg, engine):  # noqa: F811
    addresses = [f"hr{i}@co{i}.com" for i in range(5)]
    for address in addresses:
        sent_app(session, address, days_ago=6)
    status = run(factory(fail={a: TimeoutError("timed out") for a in addresses}))
    assert status.stopped_reason == f"{mailer.MAX_NETWORK_ERRORS} network errors in a row"
    assert status.followups_sent == 0 and len(status.errors) == mailer.MAX_NETWORK_ERRORS
    # nothing was marked as followed up: they are tried again next run
    assert all(a.follow_up_sent_at is None for a in session.exec(select(Application)))


def test_one_network_error_does_not_stop_the_other_followups(session, cfg, engine):  # noqa: F811
    sent_app(session, "slow@slow.com", days_ago=7)
    sent_app(session, "ok@fine.com", days_ago=6)
    status = run(factory(fail={"slow@slow.com": OSError("connection reset")}))
    assert status.followups_sent == 1 and not status.stopped_reason
    assert [m["To"] for m in sent_messages()] == ["ok@fine.com"]


def test_gmail_login_error_stops_followups_and_says_why(session, cfg, engine):  # noqa: F811
    sent_app(session, "hr@acme.com", days_ago=6)
    status = run(factory(login_error=smtplib.SMTPAuthenticationError(535, b"bad credentials")))
    assert status.auth_failed and "GMAIL_APP_PASSWORD" in status.stopped_reason
    assert status.followups_sent == 0


def test_gmail_daily_sending_limit_stops_followups(session, cfg, engine):  # noqa: F811
    sent_app(session, "a@one.com", days_ago=7)
    sent_app(session, "b@two.com", days_ago=6)
    limit = smtplib.SMTPDataError(550, b"Daily user sending limit exceeded")
    status = run(factory(fail={"a@one.com": limit}))
    assert "550" in status.stopped_reason and status.followups_sent == 0
    assert sent_messages() == []  # stops at once: never tries the next address


def test_the_stop_button_stops_followups(session, cfg, engine, monkeypatch):  # noqa: F811
    sent_app(session, "hr@acme.com", days_ago=6)
    stop = threading.Event()
    stop.set()
    monkeypatch.setattr(mailer, "stop_event", stop)
    monkeypatch.setattr(mailer, "try_start", lambda: True)
    status = run()
    assert status.followups_sent == 0 and sent_messages() == []


# ---------- Gmail when you answer a reply ----------


@pytest.mark.parametrize(
    ("error", "detail"),
    [
        (smtplib.SMTPAuthenticationError(535, b"bad"), "Gmail rejected the login"),
        (TimeoutError("timed out"), "Sending failed: TimeoutError"),
        (smtplib.SMTPServerDisconnected("gone"), "Sending failed: SMTPServerDisconnected"),
    ],
)
def test_answer_send_errors_are_a_clear_502_and_can_be_retried(
    setup,  # noqa: F811
    client,
    session,
    monkeypatch,
    error,
    detail,
):
    _, sent, _, _ = setup
    reply = make_reply(session, sent)
    monkeypatch.setattr(replies_route.settings, "DRY_RUN", False)
    monkeypatch.setattr(replies_route, "SMTP_FACTORY", factory(fail={"hr@acme.com": error}))
    if isinstance(error, smtplib.SMTPAuthenticationError):
        monkeypatch.setattr(replies_route, "SMTP_FACTORY", factory(login_error=error))
    r = client.post(f"/replies/{reply.id}/send")
    assert r.status_code == 502 and detail in r.json()["detail"]
    session.refresh(reply)
    assert reply.draft_status == "draft"  # not marked sent: the Send button still works

    monkeypatch.setattr(replies_route, "SMTP_FACTORY", factory())
    assert client.post(f"/replies/{reply.id}/send").json()["reply"]["draft_status"] == "sent"


def test_answer_send_without_gmail_settings_or_text(setup, client, session, monkeypatch):  # noqa: F811
    _, sent, _, _ = setup
    reply = make_reply(session, sent)
    monkeypatch.setattr(replies_route.settings, "DRY_RUN", False)
    monkeypatch.setattr(replies_route.settings, "GMAIL_APP_PASSWORD", "")
    r = client.post(f"/replies/{reply.id}/send")
    assert r.status_code == 400 and "GMAIL_APP_PASSWORD" in r.json()["detail"]

    reply.draft_body = ""
    session.add(reply)
    session.commit()
    r = client.post(f"/replies/{reply.id}/send")
    assert r.status_code == 400 and r.json()["detail"] == "Write an answer first"
    assert client.post("/replies/999/send").status_code == 404
    assert (
        client.put("/replies/999", json={"subject": "Re: x", "body": "Thanks, happy to talk."}).status_code
        == 404
    )


def test_a_sent_answer_cannot_be_edited(setup, client, session):  # noqa: F811
    _, sent, _, _ = setup
    reply = make_reply(session, sent)
    reply.draft_status = "sent"
    session.add(reply)
    session.commit()
    r = client.put(f"/replies/{reply.id}", json={"subject": "Re: x", "body": "Thanks, happy to talk."})
    assert r.status_code == 409


def test_replies_filter_by_label(setup, client, session):  # noqa: F811
    _, sent, _, _ = setup
    make_reply(session, sent)
    assert client.get("/replies?label=interview").json()["total"] == 1
    assert client.get("/replies?label=rejected").json()["total"] == 0


def test_bounced_followup_is_not_counted_as_sent(session, cfg, engine):  # noqa: F811
    app = sent_app(session, "gone@acme.com", days_ago=6)
    refused = smtplib.SMTPRecipientsRefused({"gone@acme.com": (550, b"no such user")})
    run(factory(fail={"gone@acme.com": refused}))
    session.refresh(app)
    assert app.status == ApplicationStatus.bounced and app.follow_up_sent_at is None


# ---------- AI errors while drafting ----------


def new_jobs(session, n):
    jobs = [Job(email=f"hr@co{i}.com", email_domain=f"co{i}.com", status=JobStatus.new) for i in range(n)]
    session.add_all(jobs)
    session.commit()
    return jobs


def test_batch_skips_a_failed_job_and_drafts_the_rest(client, session, monkeypatch):
    first, _ = new_jobs(session, 2)

    def pipeline(session, job_id):
        if job_id == first.id:
            raise agent.PipelineError("post has no email")
        return SimpleNamespace(rejected=False)

    monkeypatch.setattr(agent, "run_pipeline", pipeline)
    client.post("/drafts/batch", json={"limit": 5})
    status = client.get("/drafts/batch/status").json()
    assert (status["drafted"], status["failed"], status["done"]) == (1, 1, 2)
    assert status["error"] == f"job {first.id}: post has no email"


def test_batch_stops_when_every_ai_model_is_used_up(client, session, monkeypatch):
    new_jobs(session, 3)
    calls = []

    def pipeline(session, job_id):
        calls.append(job_id)
        raise llm.LLMExhaustedError("all models used up for today")

    monkeypatch.setattr(agent, "run_pipeline", pipeline)
    client.post("/drafts/batch", json={"limit": 5})
    status = client.get("/drafts/batch/status").json()
    assert len(calls) == 1  # the other jobs would fail the same way: not tried
    assert status["error"] == "all models used up for today" and status["running"] is False
    assert all(j.status == JobStatus.new for j in session.exec(select(Job)))  # retried next run


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (llm.LLMExhaustedError("used up"), 429),
        (llm.LLMConfigError("GROQ_API_KEY is empty"), 503),
        (agent.ProfileError("my_profile.json missing"), 503),
        (agent.PipelineError("already sent"), 409),
        (llm.LLMFormatError("not JSON"), 502),
    ],
)
def test_ai_errors_become_clear_http_errors(client, session, monkeypatch, error, code):
    [job] = new_jobs(session, 1)

    def pipeline(session, job_id):
        raise error

    monkeypatch.setattr(agent, "run_pipeline", pipeline)
    r = client.post(f"/jobs/{job.id}/draft")
    assert r.status_code == code and r.json()["detail"]


# ---------- the automatic cycle ----------


@pytest.mark.parametrize(
    ("error", "key", "failed", "tried"),
    [
        (llm.LLMExhaustedError("all used up"), "rate_limited", 0, 1),
        (llm.LLMConfigError("GROQ_API_KEY is empty"), "error", 0, 1),
        (llm.LLMFormatError("not JSON"), None, 3, 3),
        (agent.PipelineError("no email"), None, 3, 3),
    ],
)
def test_ai_errors_in_the_cycle(session, engine, monkeypatch, error, key, failed, tried):
    new_jobs(session, 3)
    calls = []

    def pipeline(session, job_id):
        calls.append(job_id)
        raise error

    monkeypatch.setattr(agent, "run_pipeline", pipeline)
    counts = automation.step_draft(None)
    assert len(calls) == tried and counts["failed"] == failed and counts["drafted"] == 0
    if key:
        assert counts[key] == str(error)
    session.expire_all()
    assert all(j.status == JobStatus.new for j in session.exec(select(Job)))  # all retried next run


def test_gmail_inbox_login_refused_pauses_sending(session, engine, monkeypatch, notifications):
    def refused(factory):
        raise inbox.InboxAuthError("IMAP login failed")

    monkeypatch.setattr(inbox, "check_inbox", refused)
    assert automation.step_replies(SimpleNamespace(imap_factory=None)) == {"error": "IMAP login failed"}
    assert automation.get_state(session, automation.SEND_PAUSED)
    assert notifications  # you are told at once


def test_inbox_not_set_up_is_skipped_quietly(session, engine, monkeypatch, notifications):
    def not_set_up(factory):
        raise inbox.InboxConfigError("GMAIL_ADDRESS is empty")

    monkeypatch.setattr(inbox, "check_inbox", not_set_up)
    assert automation.step_replies(SimpleNamespace(imap_factory=None)) == {
        "skipped": "GMAIL_ADDRESS is empty"
    }
    assert not automation.get_state(session, automation.SEND_PAUSED) and notifications == []


@pytest.mark.parametrize(
    ("job", "target", "arg"),
    [
        (automation._scheduled_cycle, "run_cycle", None),
        (automation._scheduled_scrape, "run_cycle", None),
        (automation._scheduled_sources, "sources.run_group", "remote"),
    ],
)
def test_a_crash_never_kills_the_scheduler_thread(monkeypatch, caplog, job, target, arg):
    def boom(*args, **kwargs):
        raise RuntimeError("database is locked")

    if target == "run_cycle":
        monkeypatch.setattr(automation, "run_cycle", boom)
    else:
        monkeypatch.setattr(automation.sources, "run_group", boom)
    job(*([arg] if arg else []))  # no exception escapes
    assert "crashed" in caplog.text and "database is locked" in caplog.text


@pytest.mark.parametrize(("count", "start", "end"), [(0, 9, 21), (2, 10, 10)])
def test_no_linkedin_time_when_off_or_no_window(monkeypatch, count, start, end):
    s = automation.settings
    monkeypatch.setattr(s, "LINKEDIN_SCRAPES_PER_DAY", count)
    monkeypatch.setattr(s, "LINKEDIN_START_HOUR", start)
    monkeypatch.setattr(s, "LINKEDIN_END_HOUR", end)
    assert automation.pick_scrape_times(date(2026, 12, 12)) == []


def test_a_window_too_small_for_the_gap_still_spreads_the_scrapes(monkeypatch):
    s = automation.settings
    for key, value in dict(
        LINKEDIN_SCRAPES_PER_DAY=3, LINKEDIN_START_HOUR=10, LINKEDIN_END_HOUR=12, LINKEDIN_MIN_GAP_HOURS=4
    ).items():
        monkeypatch.setattr(s, key, value)
    times = automation.pick_scrape_times(date(2026, 12, 12), random.Random(1))
    assert len(times) == 3 and times == sorted(times)
    assert all(b - a >= timedelta(minutes=40) for a, b in itertools.pairwise(times))  # 2 h / 3
