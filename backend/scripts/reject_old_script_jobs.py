"""One-time fix: jobs created BEFORE the old sent lists were imported may still be
"new" although the old scripts already emailed that recruiter. Reject them.

    cd backend && .venv/bin/python -m scripts.reject_old_script_jobs

Only touches jobs that were not sent yet (new, drafted, approved). Safe to run again.
"""

from sqlmodel import Session, func, select

from app import db
from app.models import Job, JobStatus
from app.old_sent import OLD_SCRIPT_REASON, old_script_emails

NOT_SENT_YET = [JobStatus.new, JobStatus.drafted, JobStatus.approved]


def status_counts(session: Session) -> dict[str, int]:
    rows = session.exec(select(Job.status, func.count()).group_by(Job.status)).all()
    return {s.value if hasattr(s, "value") else s: n for s, n in rows}


def reject_old_script_jobs(session: Session) -> int:
    """Returns how many jobs were changed."""
    jobs = session.exec(select(Job).where(Job.status.in_(NOT_SENT_YET))).all()
    old = old_script_emails(session, {j.email for j in jobs})
    changed = [j for j in jobs if j.email in old]
    for job in changed:
        job.status, job.reject_reason = JobStatus.rejected, OLD_SCRIPT_REASON
        session.add(job)
    session.commit()
    return len(changed)


def run() -> dict:
    db.create_db_and_tables()
    with db.new_session() as session:
        before = status_counts(session)
        changed = reject_old_script_jobs(session)
        after = status_counts(session)
    print(f"Before:  {before}")
    print(f"Changed: {changed} job(s) -> rejected ({OLD_SCRIPT_REASON})")
    print(f"After:   {after}")
    return {"before": before, "changed": changed, "after": after}


if __name__ == "__main__":
    run()
