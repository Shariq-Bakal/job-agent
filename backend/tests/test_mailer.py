"""mailer.py + send/applications/stats routes. smtplib is always fake."""

import smtplib
from datetime import UTC, datetime, timedelta
from typing import ClassVar

import pytest
from sqlmodel import select

from app import mailer
from app.models import Application, ApplicationStatus, EmailDraft, Job, JobStatus


class FakeSMTP:
    """Stands in for smtplib.SMTP. `fail` maps an address to the exception to raise."""

    instances: ClassVar[list] = []

    def __init__(self, host, port, timeout=None, fail=None, login_error=None):
        self.host, self.port = host, port
        self.sent, self.logins, self.fail, self.login_error = [], 0, fail or {}, login_error
        FakeSMTP.instances.append(self)

    def starttls(self, context=None):
        pass

    def login(self, user, password):
        self.logins += 1
        if self.login_error:
            raise self.login_error

    def send_message(self, msg):
        error = self.fail.get(msg["To"])
        if error:
            raise error
        self.sent.append(msg)

    def quit(self):
        pass


def factory(**kwargs):
    FakeSMTP.instances = []
    return lambda host, port, timeout=None: FakeSMTP(host, port, timeout, **kwargs)


@pytest.fixture
def cfg(monkeypatch, tmp_path):
    """Real-send settings with a tiny fake PDF. Each test can override with set()."""
    pdf = tmp_path / "resume.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    values = dict(
        DRY_RUN=False,
        GMAIL_ADDRESS="me@gmail.com",
        GMAIL_APP_PASSWORD="app-pass",
        RESUME_PATH=str(pdf),
        DAILY_LIMIT=70,
        PER_DOMAIN_LIMIT=2,
        MIN_DELAY_SECONDS=45,
        MAX_DELAY_SECONDS=120,
        SENDER_NAME="Test Person",
    )

    def set_(**changes):
        for key, value in {**values, **changes}.items():
            monkeypatch.setattr(mailer.settings, key, value)

    set_()
    return set_


def approved_job(session, email, status=JobStatus.approved, with_draft=True):
    job = Job(email=email, email_domain=email.split("@")[1], status=status, role="React Dev")
    session.add(job)
    session.commit()
    if with_draft:
        session.add(EmailDraft(job_id=job.id, version=2, subject=f"Hi {email}", body="Body text here."))
        session.commit()
    return job


def run(fake_factory=None, waits=None):
    assert mailer.try_start()
    mailer.run_queue(smtp_factory=fake_factory or factory(), wait=(waits if waits is not None else []).append)
    return mailer.status


def apps(session):
    session.expire_all()
    return session.exec(select(Application).order_by(Application.id)).all()


# ---------- build_message ----------


def test_build_message_attaches_pdf(tmp_path):
    pdf = tmp_path / "cv.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    msg = mailer.build_message("hr@acme.com", "Hello", "Body", pdf, "me@gmail.com", "Me")
    parts = list(msg.iter_attachments())
    assert len(parts) == 1
    assert parts[0].get_content_type() == "application/pdf"
    assert parts[0].get_filename() == "cv.pdf"
    assert msg["From"] == "Me <me@gmail.com>" and msg["To"] == "hr@acme.com"
    assert msg.get_body().get_content().strip() == "Body"


# ---------- sending ----------


def test_real_send_uses_one_connection_and_records_followup(session, cfg, engine):
    a = approved_job(session, "a@acme.com")
    approved_job(session, "b@beta.io")
    approved_job(session, "c@gamma.dev")
    waits = []
    status = run(waits=waits)

    assert status.sent == 3 and status.stopped_reason is None
    assert len(FakeSMTP.instances) == 1 and FakeSMTP.instances[0].logins == 1  # ONE login
    assert len(waits) == 2 and all(45 <= w <= 120 for w in waits)  # delay between, not after
    rows = apps(session)
    assert [r.status for r in rows] == [ApplicationStatus.sent] * 3
    gap = rows[0].follow_up_on - rows[0].sent_at
    assert gap == timedelta(days=5)  # FOLLOW_UP_DAYS default
    session.refresh(a)
    assert a.status == JobStatus.sent


def test_dry_run_never_connects(session, cfg, engine, caplog):
    caplog.set_level("INFO")
    cfg(DRY_RUN=True, GMAIL_ADDRESS="", GMAIL_APP_PASSWORD="")
    job = approved_job(session, "a@acme.com")
    status = run()
    assert status.sent == 1 and FakeSMTP.instances == []
    assert "[DRY RUN] would send to a@acme.com" in caplog.text
    draft_body = mailer.latest_v2(session, job.id).body
    assert draft_body not in caplog.text  # logs never hold the email text
    row = apps(session)[0]
    assert row.status == ApplicationStatus.dry_run and row.follow_up_on is not None
    session.refresh(job)
    assert job.status == JobStatus.approved  # still approved: will be really sent later


def test_dry_run_rows_do_not_block_real_sending(session, cfg, engine):
    cfg(DRY_RUN=True)
    approved_job(session, "a@acme.com")
    run()
    cfg(DRY_RUN=False)
    status = run()
    assert status.sent == 1 and len(FakeSMTP.instances[0].sent) == 1


def test_daily_limit_stops_the_queue(session, cfg, engine):
    cfg(DAILY_LIMIT=2)
    for i in range(4):
        approved_job(session, f"hr{i}@company{i}.com")
    status = run()
    assert status.sent == 2 and "daily limit" in status.stopped_reason


def test_per_domain_limit_skips_but_not_for_gmail(session, cfg, engine):
    for i in range(3):
        approved_job(session, f"hr{i}@acme.com")
    for i in range(3):
        approved_job(session, f"rec{i}@gmail.com")
    status = run()
    assert status.sent == 5  # 2 acme + 3 gmail
    assert [s["email"] for s in status.skipped] == ["hr2@acme.com"]
    assert "per-company limit" in status.skipped[0]["reason"]


def test_never_emails_the_same_address_twice(session, cfg, engine):
    job = approved_job(session, "a@acme.com")
    session.add(
        Application(
            job_id=job.id,
            email="a@acme.com",
            subject="old",
            sent_at=datetime.now(UTC) - timedelta(days=30),
        )
    )
    session.commit()
    status = run()
    assert status.sent == 0 and status.skipped[0]["reason"] == "already emailed"


def test_wrong_password_stops_immediately(session, cfg, engine):
    approved_job(session, "a@acme.com")
    approved_job(session, "b@beta.io")
    status = run(factory(login_error=smtplib.SMTPAuthenticationError(535, b"bad credentials")))
    assert status.sent == 0 and "GMAIL_APP_PASSWORD" in status.stopped_reason
    assert FakeSMTP.instances[0].logins == 1  # did not try again for the 2nd email
    assert apps(session) == []


def test_refused_recipient_is_bounced_and_queue_continues(session, cfg, engine):
    bad = approved_job(session, "gone@acme.com")
    approved_job(session, "ok@beta.io")
    refused = smtplib.SMTPRecipientsRefused({"gone@acme.com": (550, b"no such user")})
    status = run(factory(fail={"gone@acme.com": refused}))
    assert status.bounced == 1 and status.sent == 1
    session.refresh(bad)
    assert bad.status == JobStatus.bounced
    assert [r.status for r in apps(session)] == [ApplicationStatus.bounced, ApplicationStatus.sent]


def test_three_network_errors_in_a_row_stop(session, cfg, engine):
    emails = [f"x{i}@d{i}.com" for i in range(5)]
    for e in emails:
        approved_job(session, e)
    status = run(factory(fail={e: OSError("network down") for e in emails}))
    assert "3 network errors" in status.stopped_reason and len(status.errors) == 3


def test_job_without_v2_is_skipped(session, cfg, engine):
    approved_job(session, "a@acme.com", with_draft=False)
    assert run().skipped[0]["reason"] == "no V2 draft"


def test_stop_event_stops_the_queue(session, cfg, engine):
    approved_job(session, "a@acme.com")
    approved_job(session, "b@beta.io")

    def stop_during_delay(seconds):
        mailer.stop_event.set()

    assert mailer.try_start()
    mailer.run_queue(smtp_factory=factory(), wait=stop_during_delay)
    assert mailer.status.sent == 1 and mailer.status.stopped_reason == "stopped by you"


def test_reconnects_once_after_disconnect(cfg):
    calls = {"n": 0}

    class Flaky(FakeSMTP):
        def send_message(self, msg):
            calls["n"] += 1
            if calls["n"] == 1:
                raise smtplib.SMTPServerDisconnected("bye")
            super().send_message(msg)

    m = mailer.Mailer("me@gmail.com", "pw", smtp_factory=lambda h, p, timeout=None: Flaky(h, p))
    m.send(mailer.build_message("a@b.co", "s", "b", mailer.settings.resume_file, "me@gmail.com"))
    assert calls["n"] == 2


# ---------- config checks ----------


def test_missing_resume_or_password_is_a_clear_400(client, cfg):
    cfg(RESUME_PATH="/nope/cv.pdf")
    r = client.post("/send/queue")
    assert r.status_code == 400 and "Resume not found" in r.json()["detail"]
    cfg(GMAIL_APP_PASSWORD="")
    assert "GMAIL_APP_PASSWORD" in client.post("/send/queue").json()["detail"]


def test_docx_resume_is_refused(cfg, tmp_path):
    docx = tmp_path / "cv.docx"
    docx.write_bytes(b"x")
    cfg(RESUME_PATH=str(docx))
    with pytest.raises(mailer.SendConfigError, match="must be a PDF"):
        mailer.check_config()


# ---------- routes ----------


def test_send_routes_in_dry_run(client, session, cfg):
    cfg(DRY_RUN=True)
    approved_job(session, "a@acme.com")
    r = client.post("/send/queue")
    assert r.json() == {"started": True, "dry_run": True}
    s = client.get("/send/status").json()
    assert s["running"] is False and s["sent"] == 1 and s["sent_today"] == 1
    assert s["remaining_today"] == 69 and s["dry_run"] is True
    assert client.post("/send/stop").json() == {"stopping": False}


def test_applications_followup_filter_and_update(client, session, cfg):
    job = approved_job(session, "a@acme.com", status=JobStatus.sent)
    now = datetime.now(UTC)
    due = Application(
        job_id=job.id,
        email=job.email,
        subject="s",
        sent_at=now - timedelta(days=7),
        follow_up_on=now - timedelta(days=1),
        status=ApplicationStatus.sent,
    )
    later = Application(
        job_id=job.id,
        email="x@y.com",
        subject="s",
        sent_at=now,
        follow_up_on=now + timedelta(days=6),
        status=ApplicationStatus.sent,
    )
    session.add_all([due, later])
    session.commit()

    all_apps = client.get("/applications").json()
    assert all_apps["total"] == 2 and all_apps["items"][0]["role"] == "React Dev"
    due_list = client.get("/applications?due_followup=true").json()
    assert [i["application"]["id"] for i in due_list["items"]] == [due.id]

    r = client.patch(f"/applications/{due.id}", json={"status": "interview", "notes": "Call Monday"})
    assert r.status_code == 200 and r.json()["status"] == "interview"
    session.refresh(job)
    assert job.status == JobStatus.interview
    assert client.get("/applications?due_followup=true").json()["total"] == 0
    assert client.patch("/applications/999", json={"status": "replied"}).status_code == 404
    assert client.patch(f"/applications/{due.id}", json={"status": "nope"}).status_code == 422


def test_stats(client, session, cfg):
    approved_job(session, "a@acme.com", status=JobStatus.new)
    approved_job(session, "b@acme.com", status=JobStatus.approved)
    s = client.get("/stats").json()
    assert s["jobs_by_status"]["new"] == 1 and s["jobs_by_status"]["approved"] == 1
    assert s["jobs_by_status"]["sent"] == 0 and s["total_jobs"] == 2
    assert s["dry_run"] is False and s["followups_due"] == 0
    assert s["found_today_by_source"] == {"linkedin": 2}  # no source recorded = an old LinkedIn job


def test_stats_counts_todays_jobs_per_source(client, session, cfg):
    session.add(Job(source="greenhouse", external_id="a/1", status=JobStatus.apply_manually))
    session.add(Job(source="greenhouse", external_id="a/2", status=JobStatus.apply_manually))
    session.add(Job(source="remoteok", external_id="9", status=JobStatus.rejected))  # filtered out
    session.add(Job(source="alert:naukri", external_id="5", status=JobStatus.new, email="hr@x.com"))
    session.add(Job(source="linkedin", status=JobStatus.new, email="hr@y.com",
                    created_at=datetime.now(UTC) - timedelta(days=2)))  # fmt: skip
    session.commit()
    assert client.get("/stats").json()["found_today_by_source"] == {"greenhouse": 2, "alert:naukri": 1}


def test_manual_application_status_cannot_be_dry_run(client, session, cfg):
    job = approved_job(session, "a@acme.com", status=JobStatus.sent)
    app_row = Application(job_id=job.id, email=job.email, subject="s", status=ApplicationStatus.sent)
    session.add(app_row)
    session.commit()
    assert client.patch(f"/applications/{app_row.id}", json={"status": "dry_run"}).status_code == 422


def test_settings_reject_min_delay_above_max():
    from app.config import Settings

    with pytest.raises(ValueError, match="MIN_DELAY_SECONDS"):
        Settings(MIN_DELAY_SECONDS=200, MAX_DELAY_SECONDS=100)


def test_subject_newline_cannot_inject_headers(tmp_path):
    pdf = tmp_path / "cv.pdf"
    pdf.write_bytes(b"%PDF")
    msg = mailer.build_message("a@b.co", "Hello\r\nBcc: spy@evil.com", "Body", pdf, "me@gmail.com")
    assert msg["Subject"] == "Hello Bcc: spy@evil.com"
    assert msg["Bcc"] is None


def test_job_unapproved_while_queue_runs_is_not_sent(session, cfg, engine):
    first = approved_job(session, "a@acme.com")
    second = approved_job(session, "b@beta.io")

    def user_reruns_ai_during_delay(seconds):
        with mailer.db.new_session() as other:  # like a second browser tab
            job = other.get(Job, second.id)
            job.status = JobStatus.drafted
            other.add(job)
            other.commit()

    assert mailer.try_start()
    mailer.run_queue(smtp_factory=factory(), wait=user_reruns_ai_during_delay)
    assert mailer.status.sent == 1
    assert mailer.status.skipped[0]["reason"] == "no longer approved (now drafted)"
    assert first.id != second.id


def test_delay_also_after_a_bounce(session, cfg, engine):
    approved_job(session, "gone@acme.com")
    approved_job(session, "ok@beta.io")
    refused = smtplib.SMTPRecipientsRefused({"gone@acme.com": (550, b"no such user")})
    waits = []
    run(factory(fail={"gone@acme.com": refused}), waits=waits)
    assert len(waits) == 1


def test_email_naming_a_tech_not_in_the_profile_is_never_sent(session, cfg, engine, monkeypatch):
    """The last safety net, also for emails I approved or edited by hand."""
    monkeypatch.setattr(mailer.agent, "load_profile", lambda: {"skills": ["React", "Django"]})
    bad = approved_job(session, "a@acme.com")
    session.add(EmailDraft(job_id=bad.id, version=2, subject="React Dev", body="I built it with Power BI."))
    session.commit()
    approved_job(session, "b@other.com")  # plain body: sent
    status = run()
    assert status.sent == 1 and len(FakeSMTP.instances[0].sent) == 1
    assert status.skipped == [
        {
            "job_id": bad.id,
            "email": "a@acme.com",
            "reason": "mentions technologies not in your profile: Power BI",
        }
    ]


def test_the_sent_mime_message_has_the_whole_footer_and_the_resume(session, cfg, engine, monkeypatch):
    """The real send path (queue -> build_message -> SMTP): the message Gmail gets must end with the
    name, phone and LinkedIn lines, and carry the resume as a PDF attachment."""
    from email import message_from_bytes, policy

    from app import agent

    profile = {
        "name": "Shariq Firdous",
        "phone": "+91 7006883349",
        "linkedin": "linkedin.com/in/shariq-bakal",
        "github": "github.com/Shariq-Bakal",
    }
    monkeypatch.setattr(mailer.agent, "load_profile", lambda: profile)
    footer = agent.email_footer(profile, ["Hyderabad"])
    body = "Hi Hiring Team,\nI am applying for the Frontend Developer role.\n- Built BlogCraft\n\n" + footer
    job = approved_job(session, "career@orange.com", with_draft=False)
    session.add(EmailDraft(job_id=job.id, version=2, subject="Application for Frontend Developer", body=body))
    session.commit()

    assert run().sent == 1
    [sent] = FakeSMTP.instances[0].sent
    msg = message_from_bytes(sent.as_bytes(), policy=policy.default)  # exactly the bytes on the wire
    text = msg.get_body(("plain",)).get_content()
    assert text.rstrip("\n") == body
    assert text.rstrip("\n").endswith(
        "Available to join immediately.\nResume attached.\n\n"
        "Shariq Firdous\n+91 7006883349\nlinkedin.com/in/shariq-bakal"
    )
    [pdf] = [p for p in msg.iter_attachments()]
    assert pdf.get_content_type() == "application/pdf" and pdf.get_filename() == "resume.pdf"
    assert pdf.get_content() == b"%PDF-1.4 fake"


# ---------- MX check before sending ----------


@pytest.mark.parametrize(
    ("kind", "has"), [(None, True), ("nxdomain", False), ("noanswer", False), ("null-mx", False)]
)
def test_has_mx(fake_dns, kind, has):
    if kind:
        fake_dns["acme.com"] = kind
    assert mailer.has_mx("acme.com") is has


def test_domain_without_mx_is_never_sent_and_is_rejected(session, cfg, engine, fake_dns):
    fake_dns["no-mail.example"] = "nxdomain"
    bad = approved_job(session, "hr@no-mail.example")
    approved_job(session, "hr@good.com")
    status = run()
    assert status.sent == 1 and len(FakeSMTP.instances[0].sent) == 1
    assert status.skipped == [
        {"job_id": bad.id, "email": "hr@no-mail.example", "reason": mailer.NO_MX_REASON}
    ]
    session.refresh(bad)
    assert bad.status == JobStatus.rejected and bad.reject_reason == mailer.NO_MX_REASON


def test_dns_timeout_skips_but_keeps_the_job_approved(session, cfg, engine, fake_dns):
    fake_dns["slow.example"] = "timeout"
    job = approved_job(session, "hr@slow.example")
    status = run()
    assert status.sent == 0 and "MX lookup for slow.example failed" in status.skipped[0]["reason"]
    session.refresh(job)
    assert job.status == JobStatus.approved  # tried again next run


def test_job_without_email_is_never_sent(session):
    job = Job(company="Acme", source="lever", status=JobStatus.approved)
    session.add(job)
    session.commit()
    assert mailer.skip_reason(session, job) == "no email address (apply on the website)"
