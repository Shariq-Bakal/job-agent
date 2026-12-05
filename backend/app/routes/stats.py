"""Numbers for the dashboard cards."""

from fastapi import APIRouter, Depends
from sqlmodel import Session, func, select

from app import db, llm, mailer
from app.models import Application, Job, JobStatus
from app.routes.applications import follow_up_filter
from app.schemas import StatsOut, UsageOut

router = APIRouter(tags=["stats"])


@router.get("/stats", response_model=StatsOut)
def stats(session: Session = Depends(db.get_session)) -> StatsOut:
    """Job counts per status, today's sends and follow-ups due (4 queries)."""
    # One GROUP BY query instead of one count query per status.
    rows = session.exec(select(Job.status, func.count()).group_by(Job.status)).all()
    by_status = {s.value: 0 for s in JobStatus}
    by_status.update({s.value if hasattr(s, "value") else s: n for s, n in rows})
    followups = session.exec(select(func.count()).select_from(Application).where(*follow_up_filter())).one()
    sent_today = mailer.sent_today(session)
    return StatsOut(
        jobs_by_status=by_status,
        total_jobs=sum(by_status.values()),
        sent_today=sent_today,
        daily_limit=mailer.settings.DAILY_LIMIT,
        remaining_today=max(0, mailer.settings.DAILY_LIMIT - sent_today),
        followups_due=followups,
        dry_run=mailer.settings.DRY_RUN,
    )


@router.get("/usage", response_model=UsageOut)
def usage(session: Session = Depends(db.get_session)) -> dict:
    """AI tokens used today (per model) and on each of the last 7 days."""
    return llm.usage_summary(session)
