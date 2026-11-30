"""Request and response shapes (Pydantic). These are NOT database tables.

Think of them as the "contract" of the API: what the frontend may send
and what it gets back."""
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.models import Application, ApplicationStatus, EmailDraft, Job, JobStatus, RawPost


# ---------- jobs ----------

class JobCreate(BaseModel):
    email: EmailStr
    role: str | None = None
    company: str | None = None
    post_text: str | None = None


class JobUpdate(BaseModel):
    status: JobStatus | None = None
    notes: str | None = None
    reject_reason: str | None = None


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


class DraftEditResult(BaseModel):
    draft: EmailDraft
    problems: list[str]  # code_checks result, shown in the UI


class PipelineOut(BaseModel):
    job: Job
    rejected: bool
    v1: EmailDraft | None
    v2: EmailDraft | None
    feedback: dict


class BatchRequest(BaseModel):
    limit: int = Field(default=10, ge=1, le=50)


# ---------- applications ----------

class ApplicationUpdate(BaseModel):
    status: ApplicationStatus | None = None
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
