"""ONE short follow-up per recruiter, FOLLOW_UP_DAYS after the first email, if they
haven't replied. It goes into the same email thread (In-Reply-To / References), uses a
fixed template (no AI = nothing can be made up), and counts toward DAILY_LIMIT.
Runs inside mailer.run_queue(), on the same SMTP connection."""

import logging
import random
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from sqlmodel import Session, select

from app import mailer
from app.config import settings
from app.models import Application, ApplicationStatus, Job, JobStatus

log = logging.getLogger(__name__)

TEMPLATE = """Hi {first_name},

I'm following up on my email from {sent_date} about the {role}. I'm still very interested \
and happy to share anything else you need.

Best regards,
{signature}"""


def waiting_statuses() -> list[ApplicationStatus]:
    """Only emails still waiting for an answer. dry_run rows only while DRY_RUN is on."""
    return (
        [ApplicationStatus.sent, ApplicationStatus.dry_run] if settings.DRY_RUN else [ApplicationStatus.sent]
    )


def due_followups(session: Session) -> list[Application]:
    """No reply, no follow-up yet, follow_up_on has passed, and we know the thread id."""
    now = datetime.now(UTC)
    return list(
        session.exec(
            select(Application)
            .where(
                Application.status.in_(waiting_statuses()),
                Application.follow_up_sent_at.is_(None),
                Application.replied_at.is_(None),
                Application.message_id.is_not(None),
                Application.follow_up_on <= now,
            )
            .order_by(Application.follow_up_on)
        ).all()
    )


def reply_subject(subject: str) -> str:
    subject = mailer.one_line(subject)
    return subject if subject.lower().startswith("re:") else f"Re: {subject}"


def build_followup(app: Application, job: Job | None, profile: dict) -> EmailMessage:
    first_name = ((job.author_name if job else None) or "there").split()[0]
    role = f"{job.role} role" if job and job.role else "role in your post"
    if job and job.company:
        role += f" at {job.company}"
    name = settings.SENDER_NAME or profile.get("name") or ""
    signature = "\n".join(x for x in (name, profile.get("phone")) if x)
    sender = settings.GMAIL_ADDRESS or "dry-run@localhost"

    msg = EmailMessage()
    msg["From"] = formataddr((name, sender)) if name else sender
    msg["To"] = app.email
    msg["Subject"] = reply_subject(app.subject)
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1])
    msg["In-Reply-To"] = app.message_id  # this is what puts it in the same thread
    msg["References"] = app.message_id
    msg.set_content(
        TEMPLATE.format(
            first_name=first_name,
            role=role,
            signature=signature,
            sent_date=app.sent_at.strftime("%d %b") if app.sent_at else "last week",
        )
    )
    return msg


def send_followups(
    session: Session, smtp: mailer.Mailer | None, wait, profile: dict, wait_first: bool
) -> None:
    """Send every due follow-up. smtp=None means DRY_RUN. Updates mailer.status."""
    status = mailer.status
    network_errors = 0
    for index, app in enumerate(due_followups(session)):
        if mailer.stop_event.is_set():
            status.stopped_reason = "stopped by you"
            return
        if mailer.sent_today(session) >= settings.DAILY_LIMIT:
            status.stopped_reason = f"daily limit reached ({settings.DAILY_LIMIT})"
            return
        if smtp is not None and (index > 0 or wait_first):
            wait(random.uniform(settings.MIN_DELAY_SECONDS, settings.MAX_DELAY_SECONDS))
        job = session.get(Job, app.job_id)
        msg = build_followup(app, job, profile)
        status.current_email = app.email

        if smtp is None:
            print(
                f"\n[DRY RUN] would send FOLLOW-UP to {app.email}\nSubject: {msg['Subject']}\n"
                f"In-Reply-To: {msg['In-Reply-To']}\n{msg.get_content()}"
            )
            result = "sent"
        else:
            result = mailer.deliver(smtp, msg)

        if result == "stop":
            return
        if result == "network":
            network_errors += 1
            if network_errors >= mailer.MAX_NETWORK_ERRORS:
                status.stopped_reason = f"{mailer.MAX_NETWORK_ERRORS} network errors in a row"
                return
            continue
        network_errors = 0
        now = datetime.now(UTC)
        if result == "bounced":
            app.status, app.bounced_at = ApplicationStatus.bounced, now
            if job:
                job.status = JobStatus.bounced
                session.add(job)
            status.bounced += 1
        else:
            app.follow_up_sent_at, app.follow_up_message_id = now, msg["Message-ID"]
            status.followups_sent += 1
            log.info("Follow-up sent to %s", app.email)
        session.add(app)
        session.commit()
