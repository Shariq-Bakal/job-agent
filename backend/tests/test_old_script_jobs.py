"""Jobs for recruiters the OLD scripts already emailed: rejected up front, never drafted.
In-memory database only; the AI is a fake."""

from sqlmodel import select

from app import scraper
from app.models import Job, JobStatus, PreviouslyEmailed
from app.old_sent import OLD_SCRIPT_REASON, old_script_emails
from scripts import reject_old_script_jobs as fix
from tests.test_agent import setup  # noqa: F401  (pytest fixture)
from tests.test_scraper import GOOD


def mark_old(session, *emails):
    session.add_all(PreviouslyEmailed(email=e) for e in emails)
    session.commit()


# ---------- scraper: rejected up front ----------


def test_scraped_post_from_old_recruiter_is_rejected(session):
    mark_old(session, "hr@acme.com")  # GOOD's email is HR@Acme.com
    counts = scraper.save_posts(session, [GOOD])
    job = session.exec(select(Job)).one()
    assert job.status == JobStatus.rejected
    assert job.reject_reason == OLD_SCRIPT_REASON
    assert job.technology  # the filter details are still kept
    assert counts["rejected"] == 1 and counts["jobs_created"] == 0


def test_new_recruiter_still_passes(session):
    mark_old(session, "someone@else.com")
    scraper.save_posts(session, [GOOD])
    assert session.exec(select(Job)).one().status == JobStatus.new


def test_old_recruiter_job_is_not_reopened_by_a_better_post(session):
    session.add(
        Job(
            email="hr@acme.com",
            email_domain="acme.com",
            status=JobStatus.rejected,
            reject_reason="needs 5+ years",
        )
    )
    mark_old(session, "hr@acme.com")
    scraper.save_posts(session, [GOOD])
    assert session.exec(select(Job)).one().status == JobStatus.rejected


def test_old_script_emails_handles_more_than_one_chunk(session):
    emails = [f"r{i}@x.com" for i in range(1200)]
    mark_old(session, *emails[::2])
    assert len(old_script_emails(session, emails)) == 600


# ---------- POST /jobs ----------


def test_manual_job_for_old_recruiter_is_rejected(client, session):
    mark_old(session, "hr@acme.com")
    r = client.post("/jobs", json={"email": "HR@Acme.com"})
    assert r.status_code == 201
    assert r.json()["status"] == "rejected" and r.json()["reject_reason"] == OLD_SCRIPT_REASON


# ---------- Draft route: safety net, no AI calls ----------


def test_draft_route_refuses_old_recruiter_without_calling_ai(setup, client, session):  # noqa: F811
    fake, job = setup(status=JobStatus.new)  # e.g. a job someone set back to "new" by hand
    mark_old(session, job.email)
    r = client.post(f"/jobs/{job.id}/draft")
    assert r.status_code == 409
    assert "old script" in r.json()["detail"]
    assert fake.calls == []  # no AI calls (no tokens) spent


# ---------- one-time fix ----------


def test_fix_rejects_unsent_old_jobs_only_and_is_safe_to_rerun(engine, session, capsys):
    jobs = {
        "new": Job(email="a@x.com", email_domain="x.com", status=JobStatus.new),
        "drafted": Job(email="b@x.com", email_domain="x.com", status=JobStatus.drafted),
        "sent": Job(email="c@x.com", email_domain="x.com", status=JobStatus.sent),
        "rejected": Job(
            email="d@x.com", email_domain="x.com", status=JobStatus.rejected, reject_reason="senior role"
        ),
        "fresh": Job(email="new@y.com", email_domain="y.com", status=JobStatus.new),
    }
    session.add_all(jobs.values())
    mark_old(session, "a@x.com", "b@x.com", "c@x.com", "d@x.com")

    first = fix.run()
    assert first["changed"] == 2
    assert first["before"] == {"new": 2, "drafted": 1, "sent": 1, "rejected": 1}
    assert first["after"] == {"new": 1, "sent": 1, "rejected": 3}
    assert "Changed: 2 job(s)" in capsys.readouterr().out

    session.expire_all()
    got = {k: session.get(Job, j.id) for k, j in jobs.items()}
    assert got["new"].reject_reason == got["drafted"].reject_reason == OLD_SCRIPT_REASON
    assert got["sent"].status == JobStatus.sent  # history is never rewritten
    assert got["rejected"].reject_reason == "senior role"  # original reason kept
    assert got["fresh"].status == JobStatus.new

    assert fix.run()["changed"] == 0  # second run: nothing left to change
