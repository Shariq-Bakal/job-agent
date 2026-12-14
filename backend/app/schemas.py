"""Request and response shapes (Pydantic). These are NOT database tables.

Think of them as the "contract" of the API: what the frontend may send
and what it gets back."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.models import Application, EmailDraft, Job, JobStatus, RawPost, Reply

# ---------- jobs ----------


class JobCreate(BaseModel):
    email: EmailStr
    role: str | None = Field(default=None, max_length=100)
    company: str | None = Field(default=None, max_length=100)
    post_text: str | None = Field(default=None, max_length=20_000)


# Statuses you may set by hand. "drafted", "approved" and "sent" only come from
# their own steps (draft / approve / send), so the review gate can't be skipped.
# "applied" / "skipped" / back to "apply_manually" (undo) are the Apply manually page's buttons.
ManualJobStatus = Literal[
    "new", "rejected", "replied", "interview", "bounced", "apply_manually", "applied", "skipped"
]


class JobUpdate(BaseModel):
    status: ManualJobStatus | None = None
    notes: str | None = Field(default=None, max_length=2000)
    reject_reason: str | None = Field(default=None, max_length=300)


class CoverNote(BaseModel):
    text: str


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


class BatchStarted(BaseModel):
    started: bool
    job_ids: list[int]


class BatchStatusOut(BaseModel):
    running: bool
    total: int
    done: int
    drafted: int
    rejected: int
    failed: int
    current_job_id: int | None
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None


class RecentDraft(BaseModel):
    job_id: int
    role: str | None
    company: str | None
    status: JobStatus | None
    tags: str | None = None
    written_by: str | None
    reviewed_by: str | None
    score: float | None
    tokens: int | None
    created_at: datetime


# ---------- scraping ----------


class ScrapeStarted(BaseModel):
    started: bool
    searches: list[str]


class ScrapeStatusOut(BaseModel):
    running: bool
    current_search: str | None
    searches_done: int
    searches_total: int
    posts_found: int
    jobs_created: int
    rejected: int
    duplicates: int
    error: str | None
    blocked: bool
    started_at: datetime | None
    finished_at: datetime | None


# ---------- sending ----------


class SendStarted(BaseModel):
    started: bool
    dry_run: bool


class SendStopped(BaseModel):
    stopping: bool


class SendStatusOut(BaseModel):
    running: bool
    dry_run: bool
    sent: int
    followups_sent: int
    bounced: int
    skipped: list[dict[str, Any]]
    errors: list[str]
    stopped_reason: str | None
    auth_failed: bool
    current_email: str | None
    started_at: datetime | None
    finished_at: datetime | None
    sent_today: int
    daily_limit: int
    remaining_today: int


# ---------- dashboard numbers ----------


class StatsOut(BaseModel):
    jobs_by_status: dict[str, int]
    found_today_by_source: dict[str, int]  # jobs found today that passed the filters
    apply_manually_recent: int  # website jobs to apply to, from the last 14 days
    gulf_by_country: dict[str, int]  # Gulf jobs that passed the filters, per country
    total_jobs: int
    sent_today: int
    daily_limit: int
    remaining_today: int
    followups_due: int
    dry_run: bool


class TokenRow(BaseModel):
    model: str
    requests: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


class TokenDay(BaseModel):
    day: str
    total_tokens: int
    requests: int


class ModelStatus(BaseModel):
    spec: str
    roles: list[str]
    state: Literal["ok", "exhausted", "gone", "no key"]
    until: datetime | None
    reason: str | None


class UsageOut(BaseModel):
    today: list[TokenRow]
    today_total: int
    days: list[TokenDay]
    writer_model: str
    reviewer_model: str
    models: list[ModelStatus]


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


class RunStarted(BaseModel):
    started: bool


class InstahyreOut(BaseModel):
    enabled: bool
    dry_run: bool
    running: bool
    clicks_today: int
    would_click_today: int
    max_per_day: int
    min_score: int
    hours: str
    paused: str | None
    next_run_at: datetime | None
    ran_today: bool
    dry_ran_today: bool
    eligible: int
    log: list[dict]


class AutomationRunOut(BaseModel):
    id: int
    trigger: str
    started_at: datetime
    finished_at: datetime | None
    ok: bool | None
    error: str | None
    results: dict[str, Any]


class Notification(BaseModel):
    at: str
    title: str
    text: str
    channel: str


class AutomationOut(BaseModel):
    enabled: bool
    running: bool
    scheduler_started: bool
    next_run_at: datetime | None
    next_scrape_at: datetime | None
    next_summary_at: datetime | None
    interval_hours: float
    linkedin_enabled: bool
    linkedin_scrapes_per_day: int
    linkedin_runs_today: int
    scrape_paused_until: str | None
    auto_send: bool
    dry_run: bool
    scrape_paused: str | None
    send_paused: str | None
    runs: list[AutomationRunOut]
    notifications: list[Notification]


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
