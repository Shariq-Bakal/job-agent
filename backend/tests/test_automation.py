"""The automatic cycle: lock, auto-send quality gate, safety pauses, routes, summary.
LinkedIn, the AIs, Gmail SMTP and IMAP are all fakes."""

import json
import random
import smtplib
import threading
from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import select

from app import agent, automation, llm, mailer, scraper
from app.models import (
    Application,
    ApplicationStatus,
    AutomationRun,
    EmailDraft,
    Job,
    JobStatus,
    RawPost,
    Reply,
)
from tests.fakes import CLASSIFY_OK, PROFILE, REVIEW_OK, WRITE_OK, install_llm
from tests.test_agent import FakeLLM
from tests.test_mailer import FakeSMTP, approved_job, cfg, factory  # noqa: F401  (cfg = fixture)
from tests.test_scraper import GOOD, FakeClock, fake_page, mock_playwright


def no_wait(_seconds):
    pass


# ---------- the auto-send quality gate ----------


def v2(score=8, model="reviewer:groq:reviewer-model", problems=(), claims=(), fits=True):
    return EmailDraft(
        job_id=1,
        version=2,
        subject="s",
        body="b",
        reviewer_score=score,
        model_used=model,
        reviewer_feedback=json.dumps(
            {
                "code_check_problems": list(problems),
                "made_up_claims": list(claims),
                "job_fits_candidate": fits,
            }
        ),
    )


@pytest.mark.parametrize(
    "draft, ok, reason",
    [
        (v2(), True, None),
        (v2(score=10), True, None),
        (v2(score=7), False, "reviewer score 7/10"),
        (v2(claims=["98 Lighthouse"]), False, "made-up claims: 98 Lighthouse"),
        (v2(problems=["Numbers not in your profile: 75"]), False, "code checks"),
        (v2(model="writer-fallback"), False, "not reviewed by the reviewer model"),
    ],
)
def test_auto_send_gate(draft, ok, reason):
    passed, reasons = automation.auto_send_decision(draft)
    assert passed is ok
    if reason:
        assert any(reason in r for r in reasons)


def test_gate_marks_needs_review_with_the_reason(session):
    job = Job(email="hr@acme.com", email_domain="acme.com", status=JobStatus.drafted)
    session.add(job)
    session.commit()
    assert automation.apply_gate(session, job, v2(score=6)) == "needs_review"
    assert job.status == JobStatus.needs_review and "score 6/10" in job.reject_reason
    assert automation.apply_gate(session, job, v2()) == "auto_approved"
    assert job.status == JobStatus.approved and job.reject_reason is None


def test_you_can_approve_a_needs_review_job(client, session):
    job = Job(email="hr@acme.com", email_domain="acme.com", status=JobStatus.needs_review)
    session.add(job)
    session.commit()
    session.add(EmailDraft(job_id=job.id, version=2, subject="Hello there", body="Body text here."))
    session.commit()
    r = client.post(f"/jobs/{job.id}/approve")
    assert r.status_code == 200 and r.json()["status"] == "approved"


# ---------- one full cycle, everything faked ----------


@pytest.fixture
def world(monkeypatch, session, cfg, engine):  # noqa: F811
    """AUTO_SEND on, DRY_RUN on, one search, fake LinkedIn page with one good post,
    fake AIs that approve it, Gmail not configured for IMAP (replies step is skipped)."""
    cfg(DRY_RUN=True, GMAIL_ADDRESS="", GMAIL_APP_PASSWORD="")
    for key, value in {
        "AUTO_SEND": True,
        "SCRAPE_SEARCHES": "react hiring",
        "MAX_MINUTES_PER_SEARCH": 1,
    }.items():
        monkeypatch.setattr(automation.settings, key, value)
    monkeypatch.setattr(agent, "load_profile", lambda: PROFILE)
    monkeypatch.setattr(llm, "model_name", lambda p: f"{p}-model")
    clock = FakeClock()
    monkeypatch.setattr(scraper, "_now", clock)

    def make(page=None, reviews=(REVIEW_OK,)):
        mock_playwright(monkeypatch, page or fake_page([[GOOD]], url="https://www.linkedin.com/feed/"))
        install_llm(monkeypatch, FakeLLM([CLASSIFY_OK, WRITE_OK] * 3, list(reviews) * 3))
        return automation.Deps(
            smtp_factory=factory(),
            wait=no_wait,
            scrape_sleep=clock.sleep,
            imap_factory=lambda host: pytest.fail("real IMAP connection"),
        )

    return make


def last_run(session):
    session.expire_all()
    return session.exec(select(AutomationRun).order_by(AutomationRun.id.desc())).first()


def test_full_cycle_scrapes_drafts_and_auto_sends_in_dry_run(world, session, caplog):
    caplog.set_level("INFO")
    run_id = automation.run_cycle("manual", world())
    run = last_run(session)
    assert run.id == run_id and run.ok is True and run.finished_at is not None
    results = json.loads(run.results)
    assert results["scrape"]["jobs_created"] == 1
    assert results["draft"]["drafted"] == 1 and results["draft"]["auto_approved"] == 1
    assert results["replies"]["skipped"].startswith("GMAIL_ADDRESS")
    assert results["send"]["sent"] == 1 and results["send"]["dry_run"] is True
    assert FakeSMTP.instances == []  # DRY_RUN: Gmail never touched
    app = session.exec(select(Application)).one()
    assert app.status == ApplicationStatus.dry_run and app.message_id
    assert "[DRY RUN] would send to hr@acme.com" in caplog.text


def test_low_score_waits_for_you(world, session):
    automation.run_cycle("manual", world(reviews=[dict(REVIEW_OK, score=6)]))
    job = session.exec(select(Job)).one()
    assert job.status == JobStatus.needs_review
    assert session.exec(select(Application)).all() == []  # nothing sent


def test_auto_send_off_drafts_but_never_sends(world, session, monkeypatch):
    deps = world()
    monkeypatch.setattr(automation.settings, "AUTO_SEND", False)
    automation.run_cycle("manual", deps)
    results = json.loads(last_run(session).results)
    assert results["send"]["skipped"].startswith("AUTO_SEND is off")
    assert session.exec(select(Job)).one().status == JobStatus.drafted


def test_skip_checks_still_apply_in_the_cycle(world, session):
    from app.models import PreviouslyEmailed

    deps = world()
    job = approved_job(session, "old@x.com")  # approved earlier, but the old script emailed it
    session.add(PreviouslyEmailed(email="old@x.com"))
    session.commit()
    automation.run_cycle("manual", deps)
    assert session.exec(select(Application).where(Application.job_id == job.id)).all() == []


# ---------- the lock + failures ----------


def test_only_one_cycle_at_a_time(world, session):
    deps = world()
    assert automation._cycle_lock.acquire()
    try:
        assert automation.run_cycle("schedule", deps) is None  # skipped, not queued
    finally:
        automation._cycle_lock.release()
    assert automation.run_cycle("schedule", deps) is not None


def test_a_second_thread_is_skipped_while_a_cycle_runs(monkeypatch, engine):
    inside, release = threading.Event(), threading.Event()

    def slow_step(deps):
        inside.set()
        release.wait(5)
        return {}

    monkeypatch.setattr(automation, "STEPS", [("slow", slow_step)])
    t = threading.Thread(target=automation.run_cycle)
    t.start()
    assert inside.wait(5)
    assert automation.run_cycle("manual") is None
    assert automation.run_now() is False
    release.set()
    t.join(5)
    assert not automation._cycle_lock.locked()


def test_a_failing_step_is_logged_and_the_next_steps_still_run(monkeypatch, engine, session):
    ran = []

    def broken(deps):
        raise RuntimeError("boom")

    def fine(deps):
        ran.append("fine")
        return {"ok": 1}

    monkeypatch.setattr(automation, "STEPS", [("scrape", broken), ("send", fine)])
    automation.run_cycle("schedule")
    run = last_run(session)
    assert run.ok is False and "scrape: RuntimeError: boom" in run.error
    assert ran == ["fine"]
    assert not automation._cycle_lock.locked()  # next run can start
    assert automation.run_cycle("schedule") is not None


# ---------- safety pauses ----------


def test_linkedin_login_page_pauses_scraping_and_notifies(world, session, notifications):
    deps = world(page=fake_page([], url="https://www.linkedin.com/checkpoint/challenge"))
    automation.run_cycle("schedule", deps)
    assert automation.get_state(session, automation.SCRAPE_PAUSED)
    assert notifications[0][0] == "LinkedIn scraping stopped"
    automation.run_cycle("schedule", deps)
    results = json.loads(last_run(session).results)
    assert results["scrape"]["skipped"].startswith("scraping is paused")
    assert len(notifications) == 1  # told once, not every run
    automation.resume("scrape")
    assert automation.get_state(session, automation.SCRAPE_PAUSED) is None


def test_gmail_auth_error_pauses_sending_and_notifies(world, session, notifications, cfg):  # noqa: F811
    deps = world()
    cfg(DRY_RUN=False)
    deps.smtp_factory = factory(login_error=smtplib.SMTPAuthenticationError(535, b"bad"))
    automation.run_cycle("schedule", deps)
    assert "Gmail refused the login" in automation.get_state(session, automation.SEND_PAUSED)
    assert any(t == "Sending stopped" for t, _ in notifications)
    automation.run_cycle("schedule", deps)
    assert json.loads(last_run(session).results)["send"]["skipped"].startswith("sending is paused")


def add_sent(session, n, bounced=0):
    now = datetime.now(UTC)
    for i in range(n):
        job = Job(email=f"r{i}@c{i}.com", email_domain=f"c{i}.com", status=JobStatus.sent)
        session.add(job)
        session.commit()
        session.add(
            Application(
                job_id=job.id,
                email=job.email,
                subject="s",
                sent_at=now,
                status=ApplicationStatus.bounced if i < bounced else ApplicationStatus.sent,
                bounced_at=now if i < bounced else None,
            )
        )
    session.commit()


def test_three_bounces_over_5_percent_pause_and_name_the_jobs(session, engine, notifications):
    add_sent(session, 20, bounced=3)  # 15 %
    assert automation.check_bounce_rate(session) is True
    reason = automation.get_state(session, automation.SEND_PAUSED)
    assert "3 bounced of 20 sent in 24 h (15%" in reason
    assert "#1 r0@c0.com" in reason and "#3 r2@c2.com" in reason  # which jobs bounced
    assert notifications[0][0] == "Sending stopped"


def test_two_bounces_never_pause_even_at_a_high_rate(session, engine, notifications):
    add_sent(session, 9, bounced=2)  # 22 %, but only 2 bounces
    assert automation.check_bounce_rate(session) is False and notifications == []


def test_three_bounces_at_5_percent_or_less_do_not_pause(session, engine, notifications):
    add_sent(session, 60, bounced=3)  # exactly 5 %: not above
    assert automation.check_bounce_rate(session) is False and notifications == []


def test_third_bounce_pauses(session, engine, notifications):
    add_sent(session, 10, bounced=2)
    assert automation.check_bounce_rate(session) is False
    job = Job(email="x@bad.com", email_domain="bad.com", company="BadCo", status=JobStatus.bounced)
    session.add(job)
    session.commit()
    now = datetime.now(UTC)
    session.add(Application(job_id=job.id, email=job.email, subject="s", sent_at=now,
                            status=ApplicationStatus.bounced, bounced_at=now))  # fmt: skip
    session.commit()
    assert automation.check_bounce_rate(session) is True
    reason = automation.get_state(session, automation.SEND_PAUSED)
    assert "3 bounced of 11 sent" in reason and f"#{job.id} x@bad.com (BadCo)" in reason


def test_resume_sending_forgets_the_bounces_already_seen(session, engine, notifications):
    add_sent(session, 20, bounced=4)  # 20 %: paused
    assert automation.check_bounce_rate(session) is True
    automation.resume("send")
    assert automation.get_state(session, automation.SEND_PAUSED) is None
    assert automation.check_bounce_rate(session) is False  # the same 4 bounces don't pause it again


# ---------- limits ----------


def test_daily_limit_100_includes_followups(session, cfg, engine):  # noqa: F811
    cfg(DAILY_LIMIT=100)
    add_sent(session, 99)
    app = session.exec(select(Application)).first()
    app.follow_up_sent_at = datetime.now(UTC)
    session.add(app)
    session.commit()
    assert mailer.sent_today(session) == 100
    approved_job(session, "one.more@x.com")
    assert mailer.try_start()
    mailer.run_queue(smtp_factory=factory(), wait=no_wait)
    assert mailer.status.stopped_reason == "daily limit reached (100)" and mailer.status.sent == 0


def test_per_domain_limit_still_applies(session, cfg, engine):  # noqa: F811
    for name in ("a", "b", "c"):
        approved_job(session, f"{name}@bigcorp.com")
    assert mailer.try_start()
    mailer.run_queue(smtp_factory=factory(), wait=no_wait)
    assert mailer.status.sent == 2
    assert "per-company limit" in mailer.status.skipped[0]["reason"]


# ---------- dashboard routes + scheduler ----------


def test_automation_routes(client, engine, monkeypatch):
    r = client.get("/automation")
    assert r.status_code == 200 and r.json()["enabled"] is False
    assert client.post("/automation/enabled", json={"enabled": True}).json()["enabled"] is True
    assert client.post("/automation/enabled", json={"enabled": False}).json()["enabled"] is False
    assert client.post("/automation/resume", json={"what": "send"}).status_code == 200
    assert client.post("/automation/resume", json={"what": "bogus"}).status_code == 422

    started = []
    monkeypatch.setattr(automation, "run_cycle", lambda trigger: started.append(trigger))
    assert client.post("/automation/run-now").status_code == 202
    automation._cycle_lock.acquire()
    try:
        assert client.post("/automation/run-now").status_code == 409
    finally:
        automation._cycle_lock.release()


def test_scheduler_switch_controls_next_run(engine):
    automation.start_scheduler()
    try:
        assert automation._next_run(automation.CYCLE_JOB) is None  # off by default
        automation.set_enabled(True)
        next_run = automation._next_run(automation.CYCLE_JOB)
        assert next_run is not None
        assert timedelta(hours=1.9) < next_run - datetime.now(next_run.tzinfo) <= timedelta(hours=2)
        assert automation._next_run(automation.SUMMARY_JOB).hour == 21
        remote = automation._next_run(automation.SOURCE_JOBS["remote"])
        assert timedelta(hours=5.9) < remote - datetime.now(remote.tzinfo) <= timedelta(hours=6)
        automation.set_enabled(False)
        assert automation._next_run(automation.CYCLE_JOB) is None
    finally:
        automation.stop_scheduler()
        automation.scheduler = None


def test_daily_summary(session, engine, notifications):
    session.add(RawPost(text="post", text_hash="h1"))
    add_sent(session, 3)
    app = session.exec(select(Application)).first()
    for i, label in enumerate(["interview", "asks_question", "auto_reply"]):
        session.add(
            Reply(
                application_id=app.id,
                message_id=f"<m{i}>",
                from_email="a@b.com",
                subject="s",
                body="b",
                label=label,
            )
        )
    session.commit()
    summary = automation.daily_summary()
    assert summary == {"posts_found": 1, "emails_sent": 3, "replies": 2, "interviews": 1}
    assert notifications[0][0] == "Job Agent daily summary"
    assert "Interviews: 1" in notifications[0][1]


def test_rate_limit_leaves_jobs_for_the_next_run(world, session, monkeypatch):
    deps = world()
    for i in range(3):
        session.add(Job(email=f"hr{i}@x{i}.com", email_domain=f"x{i}.com", status=JobStatus.new))
    session.commit()
    calls = []

    def rate_limited(role, system, user, **kwargs):
        calls.append(role)
        raise llm.LLMRateLimitError("Groq rate limit (429) for m. It will be tried again in the next run.")

    install_llm(monkeypatch, rate_limited)
    automation.run_cycle("schedule", deps)
    results = json.loads(last_run(session).results)
    assert "next run" in results["draft"]["rate_limited"]
    assert len(calls) == 1  # stopped at once, no hammering
    session.expire_all()
    assert all(j.status == JobStatus.new for j in session.exec(select(Job)).all())
    assert last_run(session).ok is True  # not a failure, just "later"


def test_gate_refuses_a_draft_reviewed_by_its_own_writer():
    v1 = EmailDraft(job_id=1, version=1, subject="s", body="b", model_used="writer:groq:openai/gpt-oss-20b")
    ok, reasons = automation.auto_send_decision(v2(model="reviewer:groq:openai/gpt-oss-20b"), v1)
    assert ok is False and any("same model" in r for r in reasons)
    ok, _ = automation.auto_send_decision(v2(model="reviewer:groq:openai/gpt-oss-120b"), v1)
    assert ok is True


def test_gate_needs_the_reviewer_to_say_the_job_fits():
    ok, reasons = automation.auto_send_decision(v2(score=10, fits=False))
    assert ok is False and any("doesn't fit" in r for r in reasons)
    old = EmailDraft(
        job_id=1,
        version=2,
        subject="s",
        body="b",
        reviewer_score=10,
        model_used="reviewer:groq:x",
        reviewer_feedback=json.dumps({}),
    )
    assert automation.auto_send_decision(old)[0] is False  # drafted before this check: never auto


def test_technical_writer_scored_8_is_not_auto_sent(world, session):
    """The real case: the email scored 8/10 but the job doesn't fit -> needs_review, not sent."""
    automation.run_cycle("manual", world(reviews=[dict(REVIEW_OK, score=8, job_fits_candidate=False)]))
    job = session.exec(select(Job)).one()
    assert job.status == JobStatus.needs_review and "doesn't fit" in job.reject_reason
    assert session.exec(select(Application)).all() == []


# ---------- scraping has its own, slower schedule (LinkedIn throttles) ----------


def test_the_two_hourly_cycle_does_not_scrape_and_the_scrape_job_only_scrapes(monkeypatch):
    calls = []
    monkeypatch.setattr(automation, "run_cycle", lambda trigger, steps=None: calls.append((trigger, steps)))
    automation._scheduled_cycle()
    automation._scheduled_scrape()
    (cycle_trigger, cycle_steps), (scrape_trigger, scrape_steps) = calls
    assert cycle_trigger == "schedule"
    assert [name for name, _ in cycle_steps] == ["draft", "replies", "send"]
    assert [name for name, _ in scrape_steps] == ["scrape"] and scrape_trigger == "schedule-scrape"
    assert [name for name, _ in automation.STEPS] == ["scrape", "draft", "replies", "send"]  # "Run now"


def test_linkedin_is_scraped_at_2_random_times_a_day_at_least_4_hours_apart():
    from datetime import date

    for seed in range(50):
        times = automation.pick_scrape_times(date(2026, 12, 12), random.Random(seed))
        assert len(times) == 2
        assert all(9 <= t.hour < 21 for t in times)
        assert times[1] - times[0] >= timedelta(hours=4)
    a = automation.pick_scrape_times(date(2026, 12, 12), random.Random(1))
    b = automation.pick_scrape_times(date(2026, 12, 12), random.Random(2))
    assert a != b  # different random times


def test_planner_schedules_todays_scrapes_and_the_switch_pauses_them(engine, monkeypatch):
    now = datetime.now().astimezone()
    monkeypatch.setattr(
        automation,
        "pick_scrape_times",
        lambda day, rng=None: [now + timedelta(hours=1), now + timedelta(hours=6)],
    )
    automation.start_scheduler()
    try:
        assert automation.next_scrape_at() is None  # Automatic mode off by default: paused
        automation.set_enabled(True)
        assert abs(automation.next_scrape_at() - (now + timedelta(hours=1))) < timedelta(seconds=1)
        assert automation._next_run(automation.PLAN_JOB).hour == 0  # new random times every night
        cycle = automation._next_run(automation.CYCLE_JOB)
        assert cycle - datetime.now(cycle.tzinfo) <= timedelta(hours=2)  # the rest stays every 2 h
        automation.set_enabled(False)
        assert automation.next_scrape_at() is None
    finally:
        automation.stop_scheduler()
        automation.scheduler = None


def test_a_long_scrape_does_not_make_the_cycle_skip(world, session):
    deps = world()
    assert automation._scrape_run_lock.acquire()  # a scheduled scrape is running
    try:
        assert automation.run_cycle("schedule-scrape", deps, steps=automation.SCRAPE_STEPS) is None
        assert automation.run_cycle("schedule", deps, steps=automation.CYCLE_STEPS) is not None
        assert set(json.loads(last_run(session).results)) == {"draft", "replies", "send"}
    finally:
        automation._scrape_run_lock.release()


def test_status_shows_the_next_scrape_and_the_linkedin_switch(client):
    data = client.get("/automation").json()
    assert "next_scrape_at" in data and data["linkedin_scrapes_per_day"] == 2
    assert data["linkedin_enabled"] is True and data["linkedin_runs_today"] == 0
    assert client.post("/automation/linkedin", json={"enabled": False}).json()["linkedin_enabled"] is False
    assert client.post("/automation/linkedin", json={"enabled": True}).json()["linkedin_enabled"] is True


# ---------- LinkedIn safety ----------


def test_linkedin_switch_off_means_no_scrape_anywhere(world, session, client, monkeypatch):
    automation.set_linkedin_enabled(False)
    started = []
    monkeypatch.setattr(automation.scraper, "run_scrape", lambda *a, **k: started.append(1))
    automation.scraper.status.running = False
    deps = world()
    assert automation.step_scrape(deps) == {"skipped": "LinkedIn scraping is switched OFF on the Dashboard"}
    response = client.post("/scrape", json={})
    assert response.status_code == 409 and "switched OFF" in response.json()["detail"]
    assert started == []


def finished_scrape(*args, **kwargs):
    automation.scraper.status.running = False  # what the real run_scrape does at the end


def test_at_most_2_linkedin_scrapes_a_day(world, session, client, monkeypatch):
    monkeypatch.setattr(automation.scraper, "run_scrape", finished_scrape)
    deps = world()
    assert "skipped" not in automation.step_scrape(deps)
    assert "skipped" not in automation.step_scrape(deps)
    assert automation.step_scrape(deps)["skipped"] == "LinkedIn was already scraped 2 time(s) today (max 2)"
    assert client.post("/scrape", json={}).status_code == 409  # the button too
    session.expire_all()
    automation.set_state(session, automation.LINKEDIN_RUNS, "2000-01-01:2")  # yesterday's count
    assert automation.linkedin_runs_today(session) == 0


def test_unusual_traffic_pauses_linkedin_for_48_hours_and_warns(world, session, monkeypatch, notifications):
    def run_scrape(searches, sleep=None):
        automation.scraper.status.unusual_traffic = True
        automation.scraper.status.running = False

    monkeypatch.setattr(automation.scraper, "run_scrape", run_scrape)
    deps = world()
    automation.step_scrape(deps)
    session.expire_all()
    until = datetime.fromisoformat(automation.get_state(session, automation.SCRAPE_PAUSED_UNTIL))
    assert timedelta(hours=47.9) < until - datetime.now(UTC) <= timedelta(hours=48)
    assert notifications[-1][0] == "LinkedIn scraping stopped for 48 hours"
    assert automation.step_scrape(deps)["skipped"].startswith("scraping is paused until")
    # 48 hours later it starts again by itself
    automation.set_state(
        session, automation.SCRAPE_PAUSED_UNTIL, (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    )
    assert automation.linkedin_block_reason(session) is None
    assert automation.get_state(session, automation.SCRAPE_PAUSED) is None


def test_unfinished_runs_are_marked_interrupted_at_startup(session):
    from app.models import AutomationRun

    stuck = AutomationRun(trigger="manual")
    done = AutomationRun(trigger="schedule", finished_at=datetime.now(UTC), ok=True)
    session.add(stuck)
    session.add(done)
    session.commit()
    assert automation.mark_interrupted_runs() == 1
    session.refresh(stuck)
    session.refresh(done)
    assert (stuck.ok, stuck.error) == (False, "interrupted by restart") and stuck.finished_at
    assert done.ok is True and done.error is None
    assert automation.mark_interrupted_runs() == 0


def test_a_run_stopped_mid_step_is_still_finished(session):
    from app.models import AutomationRun

    def stop(deps):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        automation.run_cycle("manual", steps=[("draft", stop)])
    run = session.exec(select(AutomationRun)).one()
    assert run.finished_at is not None and run.ok is False and "KeyboardInterrupt" in run.error
