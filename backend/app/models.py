"""Database tables (SQLModel = SQLAlchemy table + Pydantic model in one class)."""

from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import Index, UniqueConstraint
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    """Timezone-aware now, in UTC."""
    return datetime.now(UTC)


class JobStatus(StrEnum):
    new = "new"
    rejected = "rejected"
    drafted = "drafted"
    needs_review = "needs_review"  # AUTO_SEND: the draft didn't pass the quality gate, you decide
    approved = "approved"
    sent = "sent"
    replied = "replied"
    interview = "interview"
    bounced = "bounced"
    apply_manually = "apply_manually"  # found on a website, no recruiter email: apply via the link
    applied = "applied"  # you applied on the website yourself ("I applied")
    skipped = "skipped"  # a website job you chose not to apply to ("Skip")


class ApplicationStatus(StrEnum):
    dry_run = "dry_run"  # DRY_RUN was on: printed, not sent
    sent = "sent"
    replied = "replied"
    interview = "interview"
    rejected = "rejected"  # the company said no
    bounced = "bounced"  # Gmail refused the address


class RawPost(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    author: str | None = None
    author_url: str | None = None  # profile link, to message the recruiter
    headline: str | None = None
    text: str
    post_url: str | None = None
    scraped_at: datetime = Field(default_factory=utcnow, index=True)  # daily summary: posts today
    # sha256 of the normalized text, so the same post is never stored twice
    text_hash: str = Field(unique=True, index=True)


class Job(SQLModel, table=True):
    # Performance (Part F): "WHERE status=? ORDER BY created_at DESC" reads this
    # index in order and stops after 20 rows, instead of sorting every match.
    __table_args__ = (
        Index("ix_job_status_created_at", "status", "created_at"),
        # one row per job of a website (greenhouse/razorpay/12345): the daily check skips known ones
        Index("ix_job_source_external_id", "source", "external_id", unique=True),
    )

    id: int | None = Field(default=None, primary_key=True)
    raw_post_id: int | None = Field(default=None, foreign_key="rawpost.id")
    # Always lowercase. None for a website job without a recruiter email (status apply_manually).
    email: str | None = Field(default=None, unique=True, index=True)
    email_domain: str | None = Field(default=None, index=True)
    # Where it was found: linkedin, manual, greenhouse, lever, ashby, himalayas, remoteok, remotive,
    # jobicy, weworkremotely, alert:naukri, alert:linkedin ... (None = an old LinkedIn job)
    source: str | None = Field(default=None, index=True)
    external_id: str | None = None  # the website's own id for the job
    apply_url: str | None = None  # the ORIGINAL link to apply (never re-published)
    posted_at: datetime | None = Field(default=None, index=True)  # when the website posted it
    # "same company + similar title" across all sources: normalised company, for the lookup
    company_key: str | None = Field(default=None, index=True)
    author_name: str | None = None
    role: str | None = None
    company: str | None = None
    technology: str | None = None
    min_years: int | None = None
    location: str | None = None
    status: JobStatus = Field(default=JobStatus.new, index=True)
    reject_reason: str | None = None
    match_score: int | None = Field(default=None, index=True)  # 0-100, see app/scoring.py
    tags: str | None = None  # "bond, stipend, training" from the post: shown, never a reject reason
    country: str | None = Field(default=None, index=True)  # "UAE", "Saudi Arabia", "Qatar" (Gulf mode)
    gulf_tier: int | None = None  # 1 developer, 2 IT, 3 office computer job (app/gulf.py)
    applied_via: str | None = None  # "instahyre": the clicker applied (app/instahyre.py)
    applied_at: datetime | None = None
    notes: str | None = None
    created_at: datetime = Field(default_factory=utcnow, index=True)


class EmailDraft(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="job.id", index=True)
    version: int = Field(ge=1, le=2)  # 1 = first draft, 2 = rewrite after review
    subject: str
    body: str
    reviewer_score: float | None = None
    reviewer_feedback: str | None = None
    model_used: str | None = None  # "writer:groq:qwen/..." or "reviewer:gemini:..."
    tokens_used: int | None = None  # V2 only: all AI tokens this draft cost
    created_at: datetime = Field(default_factory=utcnow)


class Application(SQLModel, table=True):
    # Due follow-ups: "follow_up_sent_at IS NULL AND follow_up_on <= now ORDER BY follow_up_on"
    # is one index range, already in order. The leading column also serves
    # "follow-ups sent today", so this replaces the old single follow_up_sent_at index.
    __table_args__ = (Index("ix_application_followup_due", "follow_up_sent_at", "follow_up_on"),)

    id: int | None = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="job.id", index=True)
    email: str = Field(index=True)  # "never email the same address twice" check
    subject: str
    sent_at: datetime | None = Field(default=None, index=True)  # daily limit check
    follow_up_on: datetime | None = None
    # No index on status on purpose (Part F): only ~6 different values, and the index
    # made SQLite skip the much better sent_at index (6.2 ms -> 0.4 ms without it).
    status: ApplicationStatus = Field(default=ApplicationStatus.sent)
    notes: str | None = None
    # Threading: replies and our follow-up point back to this Message-ID.
    message_id: str | None = Field(default=None, index=True)
    follow_up_sent_at: datetime | None = None  # max 1 follow-up
    follow_up_message_id: str | None = Field(default=None, index=True)
    replied_at: datetime | None = None  # any real reply stops follow-ups
    bounced_at: datetime | None = Field(default=None, index=True)  # bounce-rate check, every send


class PreviouslyEmailed(SQLModel, table=True):
    """Addresses emailed BEFORE this app existed (by the old scripts).
    The mailer never sends to an address in this table.
    Filled once by: python -m scripts.import_old_sent"""

    email: str = Field(primary_key=True)  # lowercased; primary key = no duplicates possible
    source: str = "old_script"
    imported_at: datetime = Field(default_factory=utcnow)


class Reply(SQLModel, table=True):
    """An email in your inbox that answers one of our emails (found by IMAP)."""

    id: int | None = Field(default=None, primary_key=True)
    application_id: int = Field(foreign_key="application.id", index=True)
    message_id: str = Field(unique=True)  # the reply's own Message-ID: never processed twice
    references: str | None = None  # for threading our answer
    from_email: str
    subject: str
    body: str
    received_at: datetime = Field(default_factory=utcnow, index=True)  # daily summary: replies today
    label: str  # interview / asks_question / rejected / auto_reply / bounce / unknown
    # Our answer: written by the AI, NEVER sent automatically.
    draft_subject: str | None = None
    draft_body: str | None = None
    draft_problems: str | None = None  # JSON list from the plain-Python checks
    draft_status: str = "none"  # none / draft / sent / dry_run
    answered_at: datetime | None = None


class AutomationRun(SQLModel, table=True):
    """One scheduler run (or a "Run now" click) and what it did."""

    id: int | None = Field(default=None, primary_key=True)
    trigger: str = "schedule"  # schedule / manual
    started_at: datetime = Field(default_factory=utcnow, index=True)
    finished_at: datetime | None = None
    ok: bool | None = None  # None while running
    results: str = "{}"  # JSON: what each step did
    error: str | None = None


class AppState(SQLModel, table=True):
    """Small key/value settings changed from the Dashboard (they survive a restart):
    scheduler on/off, and "paused" reasons set by the safety checks."""

    key: str = Field(primary_key=True)
    value: str | None = None


class SeenAlertEmail(SQLModel, table=True):
    """A job-alert email (Naukri, LinkedIn Jobs...) already read: never read twice.
    The email itself stays in Gmail untouched (read-only: not moved, deleted or marked read)."""

    message_id: str = Field(primary_key=True)
    source: str  # "alert:naukri"
    jobs_found: int = 0
    seen_at: datetime = Field(default_factory=utcnow)


class TokenUsage(SQLModel, table=True):
    """AI tokens used per local day and model (one row each), shown on the Dashboard."""

    __table_args__ = (UniqueConstraint("day", "model", name="uq_tokenusage_day_model"),)

    id: int | None = Field(default=None, primary_key=True)
    day: str = Field(index=True)  # "2026-12-04" in your local time
    model: str
    requests: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class ModelLimit(SQLModel, table=True):
    """A model that hit its DAILY limit (or no longer exists): skipped until `until`."""

    spec: str = Field(primary_key=True)  # "groq:qwen/qwen3.8-27b"
    until: datetime
    reason: str
    updated_at: datetime = Field(default_factory=utcnow)


# Saving a Job always refreshes its match score (an SQLAlchemy hook, registered on import).
import app.scoring  # noqa: E402, F401
