"""scripts/send_test_email.py: ONE real email to yourself, never to a recruiter."""

import pytest
from sqlmodel import select

from app import mailer
from app.models import Application, EmailDraft, Job, JobStatus, PreviouslyEmailed
from scripts import send_test_email as t
from tests.test_mailer import FakeSMTP


@pytest.fixture
def real(monkeypatch, tmp_path):
    """DRY_RUN stays TRUE: the script must send anyway (just this one email)."""
    pdf = tmp_path / "resume.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    for key, value in dict(
        DRY_RUN=True,
        GMAIL_ADDRESS="me@gmail.com",
        GMAIL_APP_PASSWORD="app-pass",
        RESUME_PATH=str(pdf),
        SENDER_NAME="Test Person",
    ).items():
        monkeypatch.setattr(mailer.settings, key, value)
    FakeSMTP.instances = []
    return lambda host, port, timeout=None: FakeSMTP(host, port, timeout)


def add_job(session, job_id_email="hr@acme.com", score=9.0, status=JobStatus.drafted):
    job = Job(
        email=job_id_email,
        email_domain=job_id_email.split("@")[1],
        status=status,
        role="React Developer",
        company="Acme",
    )
    session.add(job)
    session.flush()
    session.add(
        EmailDraft(
            job_id=job.id,
            version=2,
            subject="Application: React Developer",
            body="Hi,\nI have 2+ years of experience.\nResume attached.",
            reviewer_score=score,
        )
    )
    session.commit()
    return job


def test_sends_one_real_email_to_me_even_with_dry_run(session, real):
    job = add_job(session)
    assert t.send_test("Me.Personal@Gmail.com", confirm=lambda _: "y", smtp_factory=real) == "sent"
    [smtp_conn] = FakeSMTP.instances
    [msg] = smtp_conn.sent
    assert msg["To"] == "me.personal@gmail.com"  # never the recruiter
    assert msg["Subject"] == "[TEST] Application: React Developer"
    assert "2+ years of experience" in msg.get_body().get_content()
    [pdf] = list(msg.iter_attachments())
    assert pdf.get_content_type() == "application/pdf"
    # saves nothing: no application, the job is unchanged
    session.refresh(job)
    assert job.status == JobStatus.drafted
    assert session.exec(select(Application)).all() == []


def test_picks_the_requested_job_or_the_best_draft(session, real):
    low = add_job(session, "a@one.com", score=6.0)
    best = add_job(session, "b@two.com", score=9.0)
    assert t.pick_draft(session, None).job_id == best.id
    assert t.pick_draft(session, low.id).job_id == low.id


@pytest.mark.parametrize("to", ["hr@acme.com", "HR@Acme.com", "old@recruiter.com", "not-an-email"])
def test_never_sends_to_a_recruiter_or_a_bad_address(session, real, to):
    add_job(session)
    session.add(PreviouslyEmailed(email="old@recruiter.com"))
    session.commit()
    with pytest.raises(t.TestEmailError):
        t.send_test(to, confirm=lambda _: "y", smtp_factory=real)
    assert FakeSMTP.instances == []


def test_answering_no_sends_nothing(session, real):
    add_job(session)
    assert t.send_test("me@gmail.com", confirm=lambda _: "n", smtp_factory=real) == "cancelled"
    assert FakeSMTP.instances == []


def test_needs_gmail_password(session, real, monkeypatch):
    add_job(session)
    monkeypatch.setattr(mailer.settings, "GMAIL_APP_PASSWORD", "")
    with pytest.raises(t.TestEmailError, match="GMAIL_APP_PASSWORD"):
        t.send_test("me@gmail.com", confirm=lambda _: "y", smtp_factory=real)


def test_no_draft_yet(session, real):
    with pytest.raises(t.TestEmailError, match="No V2 draft"):
        t.send_test("me@gmail.com", confirm=lambda _: "y", smtp_factory=real)


def test_main_reports_refusal(session, real, capsys):
    assert t.main(["--to", "nobody", "--yes"]) == 1
    assert "Not sent" in capsys.readouterr().out
