"""Safe email sending.

Safety rules (all from .env):
  - DRY_RUN=true (default): log who would get which subject, never connect to Gmail
  - ONE SMTP connection per run (the old code logged in for every email)
  - DAILY_LIMIT per calendar day, PER_DOMAIN_LIMIT per company per day
  - random MIN..MAX delay between emails
  - never email an address twice (including addresses the old scripts emailed)
  - wrong password -> stop now; refused address -> mark bounced; 3 network errors in a row -> stop
"""

import logging
import random
import smtplib
import ssl
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path

from sqlmodel import Session, func, select

from app import agent, db
from app.config import settings
from app.models import Application, ApplicationStatus, EmailDraft, Job, JobStatus, RawPost
from app.old_sent import emailed_by_old_script

log = logging.getLogger(__name__)

SMTP_HOST, SMTP_PORT = "smtp.gmail.com", 587
# Many different recruiters use these, so the per-company limit doesn't apply.
FREE_MAIL_DOMAINS = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com"}
MAX_NETWORK_ERRORS = 3
SMTP_TIMEOUT_SECONDS = 30
DRY_RUN_SENDER = "dry-run@localhost"  # From address when DRY_RUN has no Gmail account
MAX_STATUS_TEXT = 300
MAX_SKIP_REASON = 200
BOUNCE_WINDOW = timedelta(hours=24)
MX_LOOKUP_SECONDS = 10

SmtpFactory = Callable[..., smtplib.SMTP]
Wait = Callable[[float], object]


class SendConfigError(Exception):
    """Something needed for sending is missing (resume, Gmail password...)."""


# ---------- building the email ----------


def plain_message(
    to: str,
    subject: str,
    body: str,
    sender: str,
    sender_name: str = "",
    in_reply_to: str | None = None,
    references: str | None = None,
) -> EmailMessage:
    """Build a plain-text email; in_reply_to/references put it in an existing thread."""
    msg = EmailMessage()
    msg["From"] = formataddr((sender_name, sender)) if sender_name else sender
    msg["To"] = to
    msg["Subject"] = one_line(subject)  # a newline in a header = header injection
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1] or "localhost")
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    if references:
        msg["References"] = references
    msg.set_content(body)
    return msg


def build_message(
    to: str, subject: str, body: str, resume_path: Path, sender: str, sender_name: str = ""
) -> EmailMessage:
    """Plain-text email with the resume attached as a real PDF (application/pdf)."""
    msg = plain_message(to, subject, body, sender, sender_name)
    msg.add_attachment(
        resume_path.read_bytes(), maintype="application", subtype="pdf", filename=resume_path.name
    )
    return msg


def log_dry_run(kind: str, to: str, subject: str) -> None:
    """Say what WOULD be sent. Never the body: logs must not hold email text."""
    what = f"{kind} " if kind else ""
    log.info("[DRY RUN] would send %sto %s | Subject: %s", what, to, subject)


def one_line(text: str) -> str:
    """'Hello\nBcc: x@y.com' -> 'Hello Bcc: x@y.com' (no line breaks in headers)."""
    return " ".join(text.split())


def check_config() -> None:
    """Raise SendConfigError with a clear message if we can't send."""
    resume = settings.resume_file
    if not resume.exists():
        raise SendConfigError(f"Resume not found: {resume}. Set RESUME_PATH in .env.")
    if resume.suffix.lower() != ".pdf":
        raise SendConfigError(f"Resume must be a PDF, got {resume.name}")
    if not settings.DRY_RUN and not (settings.GMAIL_ADDRESS and settings.GMAIL_APP_PASSWORD):
        raise SendConfigError("GMAIL_ADDRESS and GMAIL_APP_PASSWORD are needed when DRY_RUN=false.")


# ---------- one reusable SMTP connection ----------


class Mailer:
    """One Gmail SMTP connection, opened on the first send and reused."""

    def __init__(self, address: str, password: str, smtp_factory: SmtpFactory = smtplib.SMTP) -> None:
        self.address, self.password = address, password
        self.smtp_factory = smtp_factory
        self.conn: smtplib.SMTP | None = None

    def connect(self) -> None:
        self.conn = self.smtp_factory(SMTP_HOST, SMTP_PORT, timeout=SMTP_TIMEOUT_SECONDS)
        self.conn.starttls(context=ssl.create_default_context())
        self.conn.login(self.address, self.password)  # SMTPAuthenticationError if wrong

    def send(self, msg: EmailMessage) -> None:
        if self.conn is None:
            self.connect()
        try:
            self.conn.send_message(msg)
        except smtplib.SMTPServerDisconnected:
            log.info("SMTP disconnected, reconnecting once")
            self.connect()
            self.conn.send_message(msg)

    def close(self) -> None:
        if self.conn is not None:
            try:
                self.conn.quit()
            except (smtplib.SMTPException, OSError) as exc:  # already gone: nothing left to close
                log.debug("SMTP quit failed: %s", type(exc).__name__)
            self.conn = None


# ---------- limits (all read from the Application table) ----------


def start_of_today() -> datetime:
    """Midnight in YOUR timezone (a calendar day), converted to UTC."""
    local_midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    return local_midnight.astimezone(UTC)


def counted_statuses() -> list[ApplicationStatus]:
    """Dry-run rows only count while DRY_RUN is on, so testing never blocks real sends."""
    real = [s for s in ApplicationStatus if s != ApplicationStatus.dry_run]
    return list(ApplicationStatus) if settings.DRY_RUN else real


def sent_today(session: Session) -> int:
    """New emails + follow-ups sent today: both count toward DAILY_LIMIT."""
    new_emails = session.exec(
        select(func.count())
        .select_from(Application)
        .where(Application.sent_at >= start_of_today(), Application.status.in_(counted_statuses()))
    ).one()
    follow_ups = session.exec(
        select(func.count()).select_from(Application).where(Application.follow_up_sent_at >= start_of_today())
    ).one()
    return new_emails + follow_ups


def bounce_rate(session: Session, since: datetime | None = None) -> tuple[float, int, int]:
    """(rate, bounced, sent) for the last 24 hours (or since `since`, if that is later: the
    moment I clicked Resume sending). Bounces arrive by IMAP a bit later (bounced_at) or
    straight away when Gmail refuses the address (status bounced)."""
    window_start = datetime.now(UTC) - BOUNCE_WINDOW
    since = max(since, window_start) if since else window_start
    sent = session.exec(
        select(func.count())
        .select_from(Application)
        .where(Application.sent_at >= since, Application.status != ApplicationStatus.dry_run)
    ).one()
    bounced = session.exec(
        select(func.count()).select_from(Application).where(Application.bounced_at >= since)
    ).one()
    total = max(sent, bounced)
    return (bounced / total if total else 0.0), bounced, sent


MAX_BOUNCES_LISTED = 10


def bounced_jobs(session: Session, since: datetime | None = None) -> list[str]:
    """'#123 hr@acme.com (Acme)' for each bounce in the same window as bounce_rate()."""
    window_start = datetime.now(UTC) - BOUNCE_WINDOW
    since = max(since, window_start) if since else window_start
    rows = session.exec(
        select(Application.job_id, Application.email, Job.company)
        .join(Job, Job.id == Application.job_id)
        .where(Application.bounced_at >= since)
        .order_by(Application.bounced_at.desc())
        .limit(MAX_BOUNCES_LISTED)
    ).all()
    return [f"#{job_id} {email}" + (f" ({company})" if company else "") for job_id, email, company in rows]


def sent_today_to_domain(session: Session, domain: str) -> int:
    """Emails sent today to addresses at this domain."""
    return session.exec(
        select(func.count())
        .select_from(Application)
        .where(
            Application.sent_at >= start_of_today(),
            Application.email.like(f"%@{domain}"),
            Application.status.in_(counted_statuses()),
        )
    ).one()


def already_emailed(session: Session, email: str) -> bool:
    """True if this address already has an Application that counts (indexed lookup)."""
    return (
        session.exec(
            select(Application.id).where(
                Application.email == email, Application.status.in_(counted_statuses())
            )
        ).first()
        is not None
    )


# ---------- does the domain take email at all? ----------

NO_MX_REASON = "email domain has no MX records (cannot receive email)"
_mx_cache: dict[str, bool] = {}  # domain -> has MX; only sure answers are kept


class MXLookupError(Exception):
    """DNS did not answer (timeout, no network): unknown, try again next run."""


def has_mx(domain: str) -> bool:
    """True if the domain has MX records. False for a domain that doesn't exist or has none.
    Raises MXLookupError when DNS can't tell (the job then waits for the next run)."""
    domain = domain.lower().strip(".")
    if domain in _mx_cache:
        return _mx_cache[domain]
    import dns.exception
    import dns.resolver

    try:
        answer = dns.resolver.resolve(domain, "MX", lifetime=MX_LOOKUP_SECONDS)
        found = any(str(r.exchange).strip(".") for r in answer)  # "0 ." = "no mail here" (RFC 7505)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        found = False
    except dns.exception.DNSException as exc:
        raise MXLookupError(f"MX lookup for {domain} failed: {type(exc).__name__}") from exc
    _mx_cache[domain] = found
    return found


def skip_reason(session: Session, job: Job) -> str | None:
    """Why this job can't be sent right now, or None if it can."""
    if not job.email:
        return "no email address (apply on the website)"
    if emailed_by_old_script(session, job.email):
        return "already emailed by the old script"
    if already_emailed(session, job.email):
        return "already emailed"
    if (
        job.email_domain not in FREE_MAIL_DOMAINS
        and sent_today_to_domain(session, job.email_domain) >= settings.PER_DOMAIN_LIMIT
    ):
        return f"per-company limit ({settings.PER_DOMAIN_LIMIT}/day) for {job.email_domain}"
    return None


# ---------- status shown by GET /send/status ----------


@dataclass
class SendStatus:
    running: bool = False
    dry_run: bool = True
    sent: int = 0
    followups_sent: int = 0
    bounced: int = 0
    skipped: list[dict] = field(default_factory=list)  # [{"job_id", "email", "reason"}]
    errors: list[str] = field(default_factory=list)
    stopped_reason: str | None = None
    auth_failed: bool = False  # Gmail refused the login: the scheduler pauses sending
    current_email: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


status = SendStatus()
stop_event = threading.Event()
_lock = threading.Lock()


def try_start() -> bool:
    """Mark a send run as started. False if one is already running (thread-safe)."""
    global status
    with _lock:
        if status.running:
            return False
        stop_event.clear()
        status = SendStatus(running=True, dry_run=settings.DRY_RUN, started_at=datetime.now(UTC))
        return True


def get_status(session: Session) -> dict:
    """The run's progress plus today's count and limit, for GET /send/status."""
    data = asdict(status)
    data["dry_run"] = settings.DRY_RUN
    data["sent_today"] = sent_today(session)
    data["daily_limit"] = settings.DAILY_LIMIT
    data["remaining_today"] = max(0, settings.DAILY_LIMIT - data["sent_today"])
    return data


# ---------- the queue ----------


def latest_v2(session: Session, job_id: int) -> EmailDraft | None:
    """The newest reviewed draft for this job."""
    return session.exec(
        select(EmailDraft)
        .where(EmailDraft.job_id == job_id, EmailDraft.version == 2)
        .order_by(EmailDraft.id.desc())
    ).first()


def record(
    session: Session, job: Job, subject: str, app_status: ApplicationStatus, message_id: str | None = None
) -> Application:
    """Save an Application row and update the job."""
    now = datetime.now(UTC)
    app = Application(
        job_id=job.id, email=job.email, subject=subject, sent_at=now, status=app_status, message_id=message_id
    )
    if app_status in (ApplicationStatus.sent, ApplicationStatus.dry_run):
        app.follow_up_on = now + timedelta(days=settings.FOLLOW_UP_DAYS)
    if app_status == ApplicationStatus.sent:
        job.status = JobStatus.sent
    elif app_status == ApplicationStatus.bounced:
        job.status = JobStatus.bounced
        app.bounced_at = now
    # dry_run: the job stays "approved", so it is really sent once DRY_RUN=false.
    session.add_all([app, job])
    session.commit()
    return app


def run_queue(
    smtp_factory: SmtpFactory = smtplib.SMTP, wait: Wait | None = None, followups: bool = False
) -> None:
    """Background task: send every approved job, respecting all limits.
    followups=True (the scheduler): then send due follow-ups on the SAME connection."""
    wait = wait or stop_event.wait  # waits the delay, but wakes up at once on /send/stop
    mailer = None
    try:
        check_config()
        if not settings.DRY_RUN:
            mailer = Mailer(settings.GMAIL_ADDRESS, settings.GMAIL_APP_PASSWORD, smtp_factory)
        with db.new_session() as session:
            _send_all(session, mailer, wait)
            if followups and status.stopped_reason is None:
                from app import followup  # imported here: followup imports this module

                followup.send_followups(
                    session, mailer, wait, agent.load_profile(), wait_first=(status.sent + status.bounced) > 0
                )
    except Exception as exc:  # background task: log the traceback and show it in /send/status
        log.exception("Send queue crashed")
        status.stopped_reason = status.stopped_reason or f"{type(exc).__name__}: {exc}"
    finally:
        if mailer:
            mailer.close()
        status.running = False
        status.current_email = None
        status.finished_at = datetime.now(UTC)


def _send_all(session: Session, mailer: Mailer | None, wait: Wait) -> None:
    """Send every approved job until a limit, a stop or too many network errors."""
    job_ids = session.exec(select(Job.id).where(Job.status == JobStatus.approved).order_by(Job.id)).all()
    network_errors = 0
    for index, job_id in enumerate(job_ids):
        if stop_event.is_set():
            status.stopped_reason = "stopped by you"
            return
        # Re-counted from the database every time (2 indexed COUNTs), so a manual send in
        # another window can never push the day over the limit.
        if sent_today(session) >= settings.DAILY_LIMIT:
            status.stopped_reason = f"daily limit reached ({settings.DAILY_LIMIT})"
            return
        job = session.get(Job, job_id)
        result = _send_one(session, job, mailer)
        if result == "stop":
            return
        if result == "network":
            network_errors += 1
            if network_errors >= MAX_NETWORK_ERRORS:
                status.stopped_reason = f"{MAX_NETWORK_ERRORS} network errors in a row"
                return
            continue
        network_errors = 0
        # Wait after every real SMTP conversation (sent OR bounced), not after skips.
        if result in ("sent", "bounced") and index < len(job_ids) - 1:
            wait(random.uniform(settings.MIN_DELAY_SECONDS, settings.MAX_DELAY_SECONDS))


def _send_one(session: Session, job: Job, mailer: Mailer | None) -> str:
    """Send one job. Returns "sent", "skipped", "bounced", "network" or "stop"."""
    session.refresh(job)  # the queue started minutes ago: is it STILL approved?
    reason = skip_reason(session, job)
    if job.status != JobStatus.approved:
        reason = f"no longer approved (now {job.status.value})"
    draft = latest_v2(session, job.id)
    if not reason and draft is not None:
        reason = unknown_tech_reason(session, job, draft)
    if reason or draft is None:
        return _skip(job, reason or "no V2 draft")
    try:
        if not has_mx(job.email_domain):
            # undeliverable for good: reject it so it never comes back and never bounces
            job.status, job.reject_reason = JobStatus.rejected, NO_MX_REASON
            session.add(job)
            session.commit()
            return _skip(job, NO_MX_REASON)
    except MXLookupError as exc:  # DNS trouble: not sure, the job stays approved
        return _skip(job, str(exc)[:MAX_SKIP_REASON])

    status.current_email = job.email
    try:
        msg = build_message(
            job.email,
            draft.subject,
            draft.body,
            settings.resume_file,
            settings.GMAIL_ADDRESS or DRY_RUN_SENDER,
            sender_name(),
        )
    except (ValueError, OSError) as exc:  # bad address/header, or the resume vanished
        return _skip(job, f"could not build the email: {exc}"[:MAX_SKIP_REASON])
    if mailer is None:  # DRY_RUN
        log_dry_run("", job.email, draft.subject)
        record(session, job, draft.subject, ApplicationStatus.dry_run, msg["Message-ID"])
        status.sent += 1
        return "sent"

    result = deliver(mailer, msg)
    if result == "bounced":
        record(session, job, draft.subject, ApplicationStatus.bounced, msg["Message-ID"])
        status.bounced += 1
    elif result == "sent":
        record(session, job, draft.subject, ApplicationStatus.sent, msg["Message-ID"])
        status.sent += 1
        log.info("Sent to %s", job.email)
    return result


def unknown_tech_reason(session: Session, job: Job, draft: EmailDraft) -> str | None:
    """Last safety net before sending, also for emails I approved or edited by hand:
    never send an email that names a technology my_profile.json doesn't have."""
    try:
        profile = agent.load_profile()
    except agent.ProfileError as exc:
        return f"profile could not be read: {exc}"[:MAX_SKIP_REASON]
    raw = session.get(RawPost, job.raw_post_id) if job.raw_post_id else None
    post = raw.text if raw else ""
    unknown = agent.techs_not_in_profile(
        f"{draft.subject}\n{draft.body}", profile, job.role, agent.post_techs_of(job, post)
    )
    if unknown:
        return f"mentions technologies not in your profile: {', '.join(unknown)}"[:MAX_SKIP_REASON]
    return None


def deliver(mailer: Mailer, msg: EmailMessage) -> str:
    """Send one message and turn Gmail's answer into: sent / bounced / network / stop.
    Shared by new emails and follow-ups, so both follow the same safety rules."""
    try:
        mailer.send(msg)
    except smtplib.SMTPAuthenticationError:
        status.auth_failed = True
        status.stopped_reason = "Gmail rejected the login. Check GMAIL_APP_PASSWORD (an app password)."
        return "stop"
    except smtplib.SMTPRecipientsRefused:
        return "bounced"
    except smtplib.SMTPResponseException as exc:  # e.g. Gmail's own sending limit: stop to be safe
        status.stopped_reason = f"Gmail refused: {exc.smtp_code} {exc.smtp_error!r}"[:MAX_STATUS_TEXT]
        return "stop"
    except (smtplib.SMTPException, OSError) as exc:  # disconnects, timeouts, no internet
        status.errors.append(f"{msg['To']}: {type(exc).__name__}: {exc}"[:MAX_STATUS_TEXT])
        mailer.close()  # next send() reconnects
        return "network"
    return "sent"


def _skip(job: Job, reason: str) -> str:
    """Note why this job was not sent."""
    status.skipped.append({"job_id": job.id, "email": job.email, "reason": reason})
    return "skipped"


def sender_name() -> str:
    """SENDER_NAME from .env, else the name in my_profile.json, else no name."""
    if settings.SENDER_NAME:
        return settings.SENDER_NAME
    try:
        return agent.load_profile().get("name", "")
    except agent.ProfileError as exc:
        log.warning("No sender name: %s", exc)
        return ""
