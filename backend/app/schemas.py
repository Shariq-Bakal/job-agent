"""Request and response shapes (Pydantic). These are NOT database tables.

Think of them as the "contract" of the API: what the frontend may send
and what it gets back."""

from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.models import Application, EmailDraft, Job, RawPost, Reply

# ---------- jobs ----------


class JobCreate(BaseModel):
    email: EmailStr
    role: str | None = Field(default=None, max_length=100)
    company: str | None = Field(default=None, max_length=100)
    post_text: str | None = Field(default=None, max_length=20_000)


# Statuses you may set by hand. "drafted", "approved" and "sent" only come from
# their own steps (draft / approve / send), so the review gate can't be skipped.
ManualJobStatus = Literal["new", "rejected", "replied", "interview", "bounced"]


class JobUpdate(BaseModel):
    status: ManualJobStatus | None = None
    notes: str | None = Field(default=None, max_length=2000)
    reject_reason: str | None = Field(default=None, max_length=300)


class JobList(BaseModel):
    items: list[Job]
    total: int
    page: int
    limit: int


class JobDetail(BaseModel):
    job: Job
    raw_post: RawPost | None
    drafts: list[EmailDraft]


# ---------- drafts ----------


class DraftEdit(BaseModel):
    subject: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=20, max_length=5000)

    @field_validator("subject")
    @classmethod
    def _one_line(cls, value: str) -> str:
        return " ".join(value.split())  # no line breaks in an email header


class DraftEditResult(BaseModel):
    draft: EmailDraft
    problems: list[str]  # code_checks result, shown in the UI


class PipelineOut(BaseModel):
    job: Job
    rejected: bool
    v1: EmailDraft | None
    v2: EmailDraft | None
    feedback: dict


class ScrapeRequest(BaseModel):
    searches: list[str] | None = Field(default=None, max_length=20)  # default: SCRAPE_SEARCHES
    max_minutes_per_search: float | None = Field(default=None, gt=0, le=30)


class BatchRequest(BaseModel):
    limit: int = Field(default=10, ge=1, le=50)


# ---------- applications ----------


class ApplicationUpdate(BaseModel):
    # "dry_run" is set only by the sender, never by hand.
    status: Literal["sent", "replied", "interview", "rejected", "bounced"] | None = None
    notes: str | None = Field(default=None, max_length=2000)


class ApplicationOut(BaseModel):
    application: Application
    role: str | None
    company: str | None


class ApplicationList(BaseModel):
    items: list[ApplicationOut]
    total: int
    page: int
    limit: int


# ---------- automation + replies ----------


class EnableRequest(BaseModel):
    enabled: bool


class ResumeRequest(BaseModel):
    what: Literal["scrape", "send"]


class ReplyEdit(BaseModel):
    subject: str = Field(min_length=2, max_length=200)
    body: str = Field(min_length=10, max_length=5000)

    @field_validator("subject")
    @classmethod
    def _one_line(cls, value: str) -> str:
        return " ".join(value.split())


class ReplyOut(BaseModel):
    reply: Reply
    problems: list[str]
    to_email: str  # the recruiter we wrote to
    role: str | None
    company: str | None


class ReplyList(BaseModel):
    items: list[ReplyOut]
    total: int


# ---------- health ----------


class ModelState(BaseModel):
    spec: str  # "provider:model"
    roles: list[str]  # writer / reviewer
    state: Literal["ok", "exhausted", "gone", "no key"]


class HealthOut(BaseModel):
    ok: bool
    database: bool
    scheduler_running: bool
    scheduler_enabled_setting: bool  # RUN_SCHEDULER in .env
    dry_run: bool
    models: list[ModelState]
