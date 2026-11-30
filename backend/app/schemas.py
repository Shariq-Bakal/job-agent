"""Request and response shapes (Pydantic). These are NOT database tables.

Think of them as the "contract" of the API: what the frontend may send
and what it gets back."""
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.models import Application, EmailDraft, Job, JobStatus, RawPost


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
