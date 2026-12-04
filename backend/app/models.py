"""Database tables (SQLModel = SQLAlchemy table + Pydantic model in one class)."""
from datetime import datetime, timezone
from enum import Enum

from sqlalchemy import Index
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class JobStatus(str, Enum):
    new = "new"
    rejected = "rejected"
    drafted = "drafted"
    approved = "approved"
    sent = "sent"
    replied = "replied"
    interview = "interview"
    bounced = "bounced"


class ApplicationStatus(str, Enum):
    dry_run = "dry_run"      # DRY_RUN was on: printed, not sent
    sent = "sent"
    replied = "replied"
    interview = "interview"
    rejected = "rejected"    # the company said no
    bounced = "bounced"      # Gmail refused the address


class RawPost(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    author: str | None = None
    headline: str | None = None
    text: str
    post_url: str | None = None
    scraped_at: datetime = Field(default_factory=utcnow)
    # sha256 of the normalized text, so the same post is never stored twice
    text_hash: str = Field(unique=True, index=True)


class Job(SQLModel, table=True):
    # Performance (Part F): "WHERE status=? ORDER BY created_at DESC" reads this
    # index in order and stops after 20 rows, instead of sorting every match.
    __table_args__ = (Index("ix_job_status_created_at", "status", "created_at"),)

    id: int | None = Field(default=None, primary_key=True)
    raw_post_id: int | None = Field(default=None, foreign_key="rawpost.id")
    email: str = Field(unique=True, index=True)  # always stored lowercase
    email_domain: str = Field(index=True)
    author_name: str | None = None
    role: str | None = None
    company: str | None = None
    technology: str | None = None
    min_years: int | None = None
    location: str | None = None
    status: JobStatus = Field(default=JobStatus.new, index=True)
    reject_reason: str | None = None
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
    model_used: str | None = None
    created_at: datetime = Field(default_factory=utcnow)


class Application(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="job.id", index=True)
    email: str = Field(index=True)         # "never email the same address twice" check
    subject: str
    sent_at: datetime | None = Field(default=None, index=True)  # daily limit check
    follow_up_on: datetime | None = None
    # No index on status on purpose (Part F): only ~6 different values, and the index
    # made SQLite skip the much better sent_at index (6.2 ms -> 0.4 ms without it).
    status: ApplicationStatus = Field(default=ApplicationStatus.sent)
    notes: str | None = None


class PreviouslyEmailed(SQLModel, table=True):
    """Addresses emailed BEFORE this app existed (by the old scripts).
    The mailer never sends to an address in this table.
    Filled once by: python -m scripts.import_old_sent"""
    email: str = Field(primary_key=True)  # lowercased; primary key = no duplicates possible
    source: str = "old_script"
    imported_at: datetime = Field(default_factory=utcnow)
