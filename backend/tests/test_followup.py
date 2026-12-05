"""Follow-ups: one per recruiter, after FOLLOW_UP_DAYS, same thread, counted in DAILY_LIMIT.
Gmail is a fake SMTP object; nothing leaves the machine."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import select

from app import agent, followup, mailer
from app.models import Application, ApplicationStatus, Job, JobStatus
from tests.fakes import PROFILE
from tests.test_mailer import FakeSMTP, approved_job, cfg, factory  # noqa: F401  (cfg = fixture)


@pytest.fixture(autouse=True)
def profile(monkeypatch):
    monkeypatch.setattr(agent, "load_profile", lambda: PROFILE)


def sent_app(session, email, days_ago, status=ApplicationStatus.sent, msg_id=None, **extra):
    job = Job(
        email=email,
        email_domain=email.split("@")[1],
        status=JobStatus.sent,
        role="React Developer",
        company="Acme",
        author_name="Asha Rao",
    )
    session.add(job)
    session.commit()
    sent_at = datetime.now(UTC) - timedelta(days=days_ago)
    app = Application(
        job_id=job.id,
        email=email,
        subject="React Developer application",
        sent_at=sent_at,
        follow_up_on=sent_at + timedelta(days=5),
        status=status,
        message_id=msg_id or f"<orig-{email}>",
        **extra,
    )
    session.add(app)
    session.commit()
    return app


def run(fake_factory=None, waits=None):
    assert mailer.try_start()
    mailer.run_queue(
        smtp_factory=fake_factory or factory(),
        wait=(waits if waits is not None else []).append,
        followups=True,
    )
    return mailer.status


def sent_messages():
    return [m for inst in FakeSMTP.instances for m in inst.sent]


def test_followup_after_5_days_in_the_same_thread(session, cfg, engine):  # noqa: F811
    app = sent_app(session, "hr@acme.com", days_ago=5.1)
    status = run()
    assert status.followups_sent == 1
    [msg] = sent_messages()
    assert msg["To"] == "hr@acme.com"
    assert msg["Subject"] == "Re: React Developer application"
    assert msg["In-Reply-To"] == "<orig-hr@acme.com>" == msg["References"]
    assert "Hi Asha," in msg.get_content() and "React Developer role at Acme" in msg.get_content()
    assert list(msg.iter_attachments()) == []  # no resume the second time
    session.refresh(app)
    assert app.follow_up_sent_at is not None and app.follow_up_message_id == msg["Message-ID"]


def test_no_followup_before_5_days(session, cfg, engine):  # noqa: F811
    sent_app(session, "hr@acme.com", days_ago=4)
    assert run().followups_sent == 0 and sent_messages() == []


def test_maximum_one_followup(session, cfg, engine):  # noqa: F811
    sent_app(session, "hr@acme.com", days_ago=12)
    assert run().followups_sent == 1
    assert run().followups_sent == 0  # second run: already followed up


@pytest.mark.parametrize(
    "status, extra",
    [
        (ApplicationStatus.replied, {}),
        (ApplicationStatus.interview, {}),
        (ApplicationStatus.rejected, {}),
        (ApplicationStatus.bounced, {}),
        (ApplicationStatus.sent, {"replied_at": datetime.now(UTC)}),
    ],
)
def test_a_reply_or_bounce_stops_followups(session, cfg, engine, status, extra):  # noqa: F811
    sent_app(session, "hr@acme.com", days_ago=9, status=status, **extra)
    assert run().followups_sent == 0


def test_no_followup_without_a_thread_id(session, cfg, engine):  # noqa: F811
    app = sent_app(session, "hr@acme.com", days_ago=9)
    app.message_id = None  # sent before threading existed: can't reply in the same thread
    session.add(app)
    session.commit()
    assert run().followups_sent == 0


def test_followups_count_toward_the_daily_limit(session, cfg, engine):  # noqa: F811
    cfg(DAILY_LIMIT=2)
    approved_job(session, "new@other.com")  # 1 new email today
    sent_app(session, "a@acme.com", days_ago=6)
    sent_app(session, "b@beta.com", days_ago=6)
    status = run()
    assert status.sent == 1 and status.followups_sent == 1  # 1 + 1 = limit 2
    assert status.stopped_reason == "daily limit reached (2)"
    assert mailer.sent_today(session) == 2


def test_waits_between_new_emails_and_followups(session, cfg, engine):  # noqa: F811
    approved_job(session, "new@other.com")
    sent_app(session, "a@acme.com", days_ago=6)
    sent_app(session, "b@beta.com", days_ago=6)
    waits = []
    run(waits=waits)
    assert len(waits) == 2 and all(45 <= w <= 120 for w in waits)  # before each follow-up


def test_dry_run_followup_is_printed_not_sent(session, cfg, engine, caplog):  # noqa: F811
    caplog.set_level("INFO")
    cfg(DRY_RUN=True)
    app = sent_app(session, "hr@acme.com", days_ago=6, status=ApplicationStatus.dry_run)
    status = run()
    assert status.followups_sent == 1 and FakeSMTP.instances == []
    assert "[DRY RUN] would send FOLLOW-UP to hr@acme.com" in caplog.text
    session.refresh(app)
    assert app.follow_up_sent_at is not None


def test_followup_to_refused_address_is_bounced(session, cfg, engine):  # noqa: F811
    import smtplib

    app = sent_app(session, "gone@acme.com", days_ago=6)
    refused = smtplib.SMTPRecipientsRefused({"gone@acme.com": (550, b"no such user")})
    status = run(factory(fail={"gone@acme.com": refused}))
    assert status.bounced == 1 and status.followups_sent == 0
    session.refresh(app)
    assert app.status == ApplicationStatus.bounced and app.bounced_at is not None
    assert session.exec(select(Job)).one().status == JobStatus.bounced


def test_due_followups_ignores_dry_run_rows_when_live(session, cfg, engine):  # noqa: F811
    sent_app(session, "hr@acme.com", days_ago=9, status=ApplicationStatus.dry_run)
    assert followup.due_followups(session) == []  # cfg = DRY_RUN off
