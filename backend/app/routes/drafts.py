"""AI drafting routes: draft one job, draft a batch, edit a draft, approve a job."""

import logging
import threading
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlmodel import Session, select

from app import agent, db, llm
from app.models import EmailDraft, Job, JobStatus, RawPost
from app.routes.jobs import get_job_or_404
from app.schemas import (
    BatchRequest,
    BatchStarted,
    BatchStatusOut,
    DraftEdit,
    DraftEditResult,
    PipelineOut,
    RecentDraft,
)

log = logging.getLogger(__name__)
router = APIRouter(tags=["drafts"])


def _http_error(exc: Exception) -> HTTPException:
    """Turn pipeline errors into clear HTTP errors."""
    if isinstance(exc, llm.LLMRateLimitError):
        return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc))
    if isinstance(exc, (llm.LLMConfigError, agent.ProfileError)):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    if isinstance(exc, agent.PipelineError):
        return HTTPException(status.HTTP_409_CONFLICT, detail=str(exc))
    return HTTPException(status.HTTP_502_BAD_GATEWAY, detail=f"AI step failed: {exc}")


PIPELINE_ERRORS = (llm.LLMError, agent.ProfileError, agent.PipelineError)


@router.post("/jobs/{job_id}/draft", response_model=PipelineOut)
def draft_job(job_id: int, session: Session = Depends(db.get_session)) -> PipelineOut:
    """Run the AI pipeline for one job now (classify, write V1, review into V2)."""
    get_job_or_404(session, job_id)
    try:
        result = agent.run_pipeline(session, job_id)
    except PIPELINE_ERRORS as exc:
        session.rollback()
        raise _http_error(exc) from exc
    return PipelineOut(
        job=result.job, rejected=result.rejected, v1=result.v1, v2=result.v2, feedback=result.feedback
    )


@router.put("/drafts/{draft_id}", response_model=DraftEditResult)
def edit_draft(draft_id: int, data: DraftEdit, session: Session = Depends(db.get_session)) -> DraftEditResult:
    """Save your edit of a draft and re-run the code checks on it."""
    draft = session.get(EmailDraft, draft_id)
    if draft is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"Draft {draft_id} not found")
    job = session.get(Job, draft.job_id)
    if job and job.status in agent.BLOCKED_STATUSES:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="This email was already sent")
    draft.subject, draft.body = data.subject.strip(), data.body.strip()
    session.add(draft)
    session.commit()
    session.refresh(draft)
    return DraftEditResult(draft=draft, problems=_problems_for(session, draft, job))


def _problems_for(session: Session, draft: EmailDraft, job: Job | None) -> list[str]:
    """code_checks for an edited draft (numbers from the post are allowed)."""
    try:
        profile = agent.load_profile()
    except agent.ProfileError as exc:
        return [str(exc)]
    raw = session.get(RawPost, job.raw_post_id) if job and job.raw_post_id else None
    post = raw.text if raw else ""
    relocate_to = agent.relocation_cities(job, post) if job else []
    footer = agent.email_footer(profile, relocate_to)
    return agent.code_checks(
        draft.subject,
        draft.body,
        profile,
        post,
        relocation=bool(relocate_to),
        footer=footer,
        role=job.role if job else None,
        post_techs=agent.post_techs_of(job, post) if job else None,
    )


@router.post("/jobs/{job_id}/approve", response_model=Job)
def approve_job(job_id: int, session: Session = Depends(db.get_session)) -> Job:
    """Human in the loop: only approved jobs are ever sent."""
    job = get_job_or_404(session, job_id)
    if job.status not in (JobStatus.drafted, JobStatus.needs_review, JobStatus.approved):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"Only drafted jobs can be approved (this one is {job.status.value})",
        )
    v2 = session.exec(select(EmailDraft).where(EmailDraft.job_id == job_id, EmailDraft.version == 2)).first()
    if v2 is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="No V2 draft to approve. Draft it first.")
    job.status = JobStatus.approved
    session.add(job)
    session.commit()
    session.refresh(job)
    return job


# ---------- batch drafting in the background ----------


@dataclass
class BatchStatus:
    running: bool = False
    total: int = 0
    done: int = 0
    drafted: int = 0
    rejected: int = 0
    failed: int = 0
    current_job_id: int | None = None
    error: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


batch_status = BatchStatus()
_lock = threading.Lock()


def run_batch(job_ids: list[int]) -> None:
    """Background task: draft each job in turn; stop early if every job would fail the same way."""
    try:
        for job_id in job_ids:
            batch_status.current_job_id = job_id
            with db.new_session() as session:
                try:
                    result = agent.run_pipeline(session, job_id)
                    if result.rejected:
                        batch_status.rejected += 1
                    else:
                        batch_status.drafted += 1
                except (llm.LLMConfigError, agent.ProfileError, llm.LLMRateLimitError) as exc:
                    session.rollback()
                    batch_status.error = str(exc)  # every job would fail the same way
                    break
                except PIPELINE_ERRORS as exc:
                    session.rollback()
                    batch_status.failed += 1
                    batch_status.error = f"job {job_id}: {exc}"
                    log.warning("Drafting job %s failed: %s", job_id, exc)
            batch_status.done += 1
    finally:
        batch_status.running = False
        batch_status.current_job_id = None
        batch_status.finished_at = datetime.now(UTC)


@router.post("/drafts/batch", response_model=BatchStarted, status_code=status.HTTP_202_ACCEPTED)
def draft_batch(
    body: BatchRequest, background: BackgroundTasks, session: Session = Depends(db.get_session)
) -> BatchStarted:
    """Draft the newest N "new" jobs in the background."""
    global batch_status
    job_ids = session.exec(
        select(Job.id)
        .where(Job.status == JobStatus.new)
        .order_by(Job.created_at.desc(), Job.id.desc())
        .limit(body.limit)
    ).all()
    with _lock:
        if batch_status.running:
            raise HTTPException(status.HTTP_409_CONFLICT, detail="A batch is already running")
        batch_status = BatchStatus(running=bool(job_ids), total=len(job_ids), started_at=datetime.now(UTC))
    if job_ids:
        background.add_task(run_batch, list(job_ids))
    return BatchStarted(started=bool(job_ids), job_ids=list(job_ids))


@router.get("/drafts/batch/status", response_model=BatchStatusOut)
def draft_batch_status() -> dict:
    """Progress of the background batch."""
    return asdict(batch_status)


@router.get("/drafts/recent", response_model=list[RecentDraft])
def recent_drafts(
    limit: int = Query(default=10, ge=1, le=50), session: Session = Depends(db.get_session)
) -> list[dict]:
    """The latest drafts: who wrote them, who reviewed them, score and tokens (3 queries, not 2N+1)."""
    v2s = session.exec(
        select(EmailDraft).where(EmailDraft.version == 2).order_by(EmailDraft.id.desc()).limit(limit)
    ).all()
    job_ids = [d.job_id for d in v2s]
    jobs = {j.id: j for j in session.exec(select(Job).where(Job.id.in_(job_ids))).all()}
    v1s = {
        d.job_id: d
        for d in session.exec(
            select(EmailDraft).where(EmailDraft.version == 1, EmailDraft.job_id.in_(job_ids))
        ).all()
    }
    return [
        {
            "job_id": d.job_id,
            "role": jobs[d.job_id].role if d.job_id in jobs else None,
            "company": jobs[d.job_id].company if d.job_id in jobs else None,
            "status": jobs[d.job_id].status if d.job_id in jobs else None,
            "tags": jobs[d.job_id].tags if d.job_id in jobs else None,
            "written_by": v1s[d.job_id].model_used if d.job_id in v1s else None,
            "reviewed_by": d.model_used,
            "score": d.reviewer_score,
            "tokens": d.tokens_used,
            "created_at": d.created_at,
        }
        for d in v2s
    ]
