"""Job routes: list, read, add by hand, update."""

from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import ColumnElement, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, func, select

from app import agent
from app.cover_note import cover_note
from app.db import get_session
from app.filters import normalize_email, tags_text, text_hash
from app.models import EmailDraft, Job, JobStatus, RawPost
from app.old_sent import OLD_SCRIPT_REASON, emailed_by_old_script
from app.schemas import CoverNote, JobCreate, JobDetail, JobList, JobUpdate

router = APIRouter(prefix="/jobs", tags=["jobs"])


# ---------- helpers ----------


def source_filter(value: str) -> ColumnElement[bool]:
    names = [v.strip() for v in value.split(",") if v.strip()]
    prefixes = [Job.source.startswith(n) for n in names if n.endswith(":")]
    exact = [n for n in names if not n.endswith(":")]
    return or_(Job.source.in_(exact), *prefixes)


def get_job_or_404(session: Session, job_id: int) -> Job:
    """The job, or a 404 error."""
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"Job {job_id} not found")
    return job


def email_conflict(email: str) -> HTTPException:
    """409: one job per email address."""
    return HTTPException(status.HTTP_409_CONFLICT, detail=f"A job with email {email} already exists")


def job_date():  # noqa: ANN201  (an SQL expression)
    """When the job was posted, or when we found it if the website gave no date."""
    return func.coalesce(Job.posted_at, Job.created_at)


# ---------- routes ----------


def region_filter(region: str | None, country: str | None) -> list:
    """WHERE rules for the Gulf / India filter (an empty list = no filter)."""
    rules = []
    if region == "gulf" or country:
        rules.append(Job.country.is_not(None))
    if region == "india":
        rules.append(Job.country.is_(None))
    if country:
        rules.append(Job.country == country)
    return rules


@router.get("", response_model=JobList)
def list_jobs(
    status_: JobStatus | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    days: int | None = Query(default=None, ge=1, le=365),
    sort: Literal["newest", "score"] = "newest",
    source: str | None = Query(default=None, max_length=200),
    region: Literal["gulf", "india"] | None = None,
    country: str | None = Query(default=None, max_length=40),
    session: Session = Depends(get_session),
) -> JobList:
    """One page of jobs, newest first, optionally of one status.
    days: only jobs posted (or, when the posted date is unknown, found) in the last N days.
    Older jobs are only hidden, never deleted. sort=score: best match first (see app/scoring.py).
    source: "greenhouse,lever" = any of them; "alert:" (ends with ":") = every source starting with it.
    region=gulf: Gulf jobs only (country=UAE: one country), Tier 1 (developer) first;
    region=india: everything else (India and remote)."""
    query = select(Job)
    count_query = select(func.count()).select_from(Job)
    if status_ is not None:
        query = query.where(Job.status == status_)
        count_query = count_query.where(Job.status == status_)
    if source:
        by_source = source_filter(source)
        query, count_query = query.where(by_source), count_query.where(by_source)
    for rule in region_filter(region, country):
        query, count_query = query.where(rule), count_query.where(rule)
    if days is not None:
        recent = job_date() >= datetime.now(UTC) - timedelta(days=days)
        query = query.where(recent)
        count_query = count_query.where(recent)

    total = session.exec(count_query).one()
    # website jobs: newest POSTED first; everything else keeps the found-date order
    newest = job_date() if status_ == JobStatus.apply_manually else Job.created_at
    order = [newest.desc(), Job.id.desc()]
    if sort == "score":
        order.insert(0, Job.match_score.desc())
    if region == "gulf":
        order.insert(0, Job.gulf_tier.asc())
    items = session.exec(query.order_by(*order).offset((page - 1) * limit).limit(limit)).all()
    return JobList(items=items, total=total, page=page, limit=limit)


@router.get("/{job_id}/cover-note", response_model=CoverNote)
def get_cover_note(job_id: int, session: Session = Depends(get_session)) -> CoverNote:
    """A short note to paste into a job website's application form (from my_profile.json)."""
    job = get_job_or_404(session, job_id)
    try:
        profile = agent.load_profile()
    except agent.ProfileError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    return CoverNote(text=cover_note(job, profile))


@router.get("/{job_id}", response_model=JobDetail)
def get_job(job_id: int, session: Session = Depends(get_session)) -> JobDetail:
    """A job with its LinkedIn post and drafts."""
    job = get_job_or_404(session, job_id)
    raw_post = session.get(RawPost, job.raw_post_id) if job.raw_post_id else None
    drafts = session.exec(
        select(EmailDraft)
        .where(EmailDraft.job_id == job.id)
        .order_by(EmailDraft.version, EmailDraft.id.desc())
    ).all()
    return JobDetail(job=job, raw_post=raw_post, drafts=drafts)


@router.post("", response_model=Job, status_code=status.HTTP_201_CREATED)
def create_job(data: JobCreate, session: Session = Depends(get_session)) -> Job:
    """Add a job by hand (rejected straight away if the old scripts emailed this address)."""
    email = normalize_email(data.email)
    if session.exec(select(Job).where(Job.email == email)).first():
        raise email_conflict(email)

    raw_post_id = None
    if data.post_text and data.post_text.strip():
        h = text_hash(data.post_text)
        raw_post = session.exec(select(RawPost).where(RawPost.text_hash == h)).first()
        if raw_post is None:
            raw_post = RawPost(text=data.post_text, text_hash=h)
            session.add(raw_post)
            session.flush()  # assigns raw_post.id without committing yet
        raw_post_id = raw_post.id

    job = Job(
        email=email,
        email_domain=email.split("@", 1)[1],
        role=data.role,
        company=data.company,
        raw_post_id=raw_post_id,
        tags=tags_text(data.post_text or ""),
        source="manual",
    )
    if emailed_by_old_script(session, email):
        job.status, job.reject_reason = JobStatus.rejected, OLD_SCRIPT_REASON
    session.add(job)
    try:
        session.commit()
    except IntegrityError as exc:
        # Another request inserted the same email between our check and commit.
        session.rollback()
        raise email_conflict(email) from exc
    session.refresh(job)
    return job


@router.patch("/{job_id}", response_model=Job)
def update_job(job_id: int, data: JobUpdate, session: Session = Depends(get_session)) -> Job:
    """Change a job's status, notes or reject reason by hand."""
    job = get_job_or_404(session, job_id)
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Nothing to update")
    for field, value in changes.items():
        setattr(job, field, value)
    session.add(job)
    session.commit()
    session.refresh(job)
    return job
