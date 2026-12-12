"""Numbers for the dashboard cards."""

from fastapi import APIRouter, Depends
from sqlmodel import Session, func, select

from app import db, llm, mailer, sources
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
        found_today_by_source=found_today_by_source(session),
        jobs_by_status=by_status,
        total_jobs=sum(by_status.values()),
        sent_today=sent_today,
        daily_limit=mailer.settings.DAILY_LIMIT,
        remaining_today=max(0, mailer.settings.DAILY_LIMIT - sent_today),
        followups_due=followups,
        dry_run=mailer.settings.DRY_RUN,
    )


def found_today_by_source(session: Session) -> dict[str, int]:
    """Jobs found today that passed the filters, per source ("linkedin", "greenhouse", ...)."""
    rows = session.exec(
        select(Job.source, func.count())
        .where(Job.created_at >= mailer.start_of_today(), Job.status != JobStatus.rejected)
        .group_by(Job.source)
    ).all()
    counts: dict[str, int] = {}
    for source, n in rows:
        name = source or "linkedin"  # jobs from before sources were recorded came from LinkedIn
        counts[name] = counts.get(name, 0) + n
    return dict(sorted(counts.items(), key=lambda kv: -kv[1]))


@router.get("/usage", response_model=UsageOut)
def usage(session: Session = Depends(db.get_session)) -> dict:
    """AI tokens used today (per model) and on each of the last 7 days."""
    return llm.usage_summary(session)


@router.get("/sources/last-runs")
def source_last_runs() -> dict[str, dict]:
    """What each website / alert source found on its last run (or its error)."""
    return sources.last_runs()
