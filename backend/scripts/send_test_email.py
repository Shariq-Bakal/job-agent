"""Send ONE real test email to yourself, to see exactly what a recruiter would get.

    cd backend && .venv/bin/python -m scripts.send_test_email --to you@example.com
    cd backend && .venv/bin/python -m scripts.send_test_email --to you@example.com --job 398

- Uses a real V2 draft (--job, or the best-scored latest draft) and your real resume PDF.
- Sends for real even when DRY_RUN=true, but ONLY this one email, ONLY to --to.
- Refuses an address that belongs to a job or that the old scripts emailed (never a recruiter).
- Asks "Send? [y/N]" first (skip with --yes). Saves nothing: no Application row, the job's
  status does not change, the daily limit is not touched.
Needs GMAIL_ADDRESS and GMAIL_APP_PASSWORD in backend/.env.
"""
import argparse
import smtplib
import sys

from sqlmodel import Session, select

from app import db, mailer
from app.config import settings
from app.filters import is_valid_email, normalize_email
from app.models import EmailDraft, Job
from app.old_sent import emailed_by_old_script


class TestEmailError(Exception):
    pass


def check_recipient(session: Session, to: str) -> str:
    to = normalize_email(to)
    if not is_valid_email(to):
        raise TestEmailError(f"Not a valid email address: {to}")
    if session.exec(select(Job).where(Job.email == to)).first():
        raise TestEmailError(f"{to} belongs to a recruiter's job: a test email never goes there")
    if emailed_by_old_script(session, to):
        raise TestEmailError(f"{to} was emailed by the old scripts (a recruiter): refusing")
    return to


def pick_draft(session: Session, job_id: int | None) -> EmailDraft:
    query = select(EmailDraft).where(EmailDraft.version == 2)
    if job_id is not None:
        query = query.where(EmailDraft.job_id == job_id)
    # the best score first, then the newest
    draft = session.exec(query.order_by(EmailDraft.reviewer_score.desc(),
                                        EmailDraft.created_at.desc())).first()
    if draft is None:
        raise TestEmailError(f"No V2 draft{f' for job {job_id}' if job_id else ''} yet: draft a job first")
    return draft


def check_sending_config() -> None:
    """Like mailer.check_config(), but always as if DRY_RUN=false (this email is real)."""
    resume = settings.resume_file
    if not resume.exists() or resume.suffix.lower() != ".pdf":
        raise TestEmailError(f"Resume PDF not found: {resume}. Set RESUME_PATH in .env.")
    if not (settings.GMAIL_ADDRESS and settings.GMAIL_APP_PASSWORD):
        raise TestEmailError("GMAIL_ADDRESS and GMAIL_APP_PASSWORD must be set in backend/.env")


def send_test(to: str, job_id: int | None = None, confirm=input, smtp_factory=smtplib.SMTP) -> str:
    """Returns "sent" or "cancelled". Raises TestEmailError for anything unsafe or missing."""
    check_sending_config()
    with db.new_session() as session:
        to = check_recipient(session, to)
        draft = pick_draft(session, job_id)
        job = session.get(Job, draft.job_id)
        subject = f"[TEST] {draft.subject}"
        msg = mailer.build_message(to, subject, draft.body, settings.resume_file,
                                   settings.GMAIL_ADDRESS, mailer._sender_name())
    print(f"Job #{job.id}: {job.role} | {job.company}  (score {draft.reviewer_score})")
    print(f"From: {msg['From']}\nTo: {to}\nSubject: {subject}\n\n{draft.body}\n")
    print(f"Attachment: {settings.resume_file.name} ({settings.resume_file.stat().st_size // 1024} KB, PDF)")
    print(f"(The recruiter {job.email} is NOT emailed. DRY_RUN={settings.DRY_RUN} is ignored for this one email.)")
    if confirm(f"\nSend this ONE real email to {to}? [y/N] ").strip().lower() not in ("y", "yes"):
        return "cancelled"
    sender = mailer.Mailer(settings.GMAIL_ADDRESS, settings.GMAIL_APP_PASSWORD, smtp_factory)
    try:
        result = mailer.deliver(sender, msg)
    finally:
        sender.close()
    if result != "sent":
        raise TestEmailError(f"Not sent ({result}): {mailer.status.stopped_reason or mailer.status.errors[-1:]}")
    return "sent"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Send ONE real test email to yourself.")
    parser.add_argument("--to", required=True, help="your own email address")
    parser.add_argument("--job", type=int, help="job id whose V2 draft to send (default: best draft)")
    parser.add_argument("--yes", action="store_true", help="don't ask before sending")
    args = parser.parse_args(argv)
    db.create_db_and_tables()
    try:
        result = send_test(args.to, args.job, confirm=(lambda _: "y") if args.yes else input)
    except TestEmailError as exc:
        print(f"Not sent: {exc}")
        return 1
    print("Sent. Check your inbox." if result == "sent" else "Cancelled. Nothing was sent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
