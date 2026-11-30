"""Database tables (SQLModel = SQLAlchemy table + Pydantic model in one class)."""
from datetime import datetime, timezone
from enum import Enum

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
    status: ApplicationStatus = Field(default=ApplicationStatus.sent, index=True)
    notes: str | None = None
