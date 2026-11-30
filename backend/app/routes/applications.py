"""Tracker routes: list applications (with follow-ups due) and update their status."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlmodel import Session, func, select

from app import db, mailer
from app.models import Application, ApplicationStatus, Job, JobStatus
from app.schemas import ApplicationList, ApplicationOut, ApplicationUpdate

router = APIRouter(prefix="/applications", tags=["applications"])

# When you mark an application, the job follows along.
JOB_STATUS_FOR = {
    ApplicationStatus.replied: JobStatus.replied,
    ApplicationStatus.interview: JobStatus.interview,
    ApplicationStatus.bounced: JobStatus.bounced,
}


def follow_up_filter():
    """Waiting for a reply (sent, or dry_run while DRY_RUN is on) and follow_up_on has passed."""
    waiting = [ApplicationStatus.sent]
    if mailer.settings.DRY_RUN:
        waiting.append(ApplicationStatus.dry_run)
    now = datetime.now(timezone.utc)
    return (Application.status.in_(waiting), Application.follow_up_on <= now)


@router.get("", response_model=ApplicationList)
def list_applications(
    due_followup: bool = False,
    status_: ApplicationStatus | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    session: Session = Depends(db.get_session),
):
    filters = []
    if due_followup:
        filters.extend(follow_up_filter())
    if status_ is not None:
        filters.append(Application.status == status_)

    total = session.exec(select(func.count()).select_from(Application).where(*filters)).one()
    # One query with a JOIN gets role/company for every row (no query per row).
    rows = session.exec(
        select(Application, Job.role, Job.company)
        .join(Job, Job.id == Application.job_id)
        .where(*filters)
        .order_by(Application.sent_at.desc(), Application.id.desc())
        .offset((page - 1) * limit).limit(limit)
    ).all()
    items = [ApplicationOut(application=a, role=role, company=company) for a, role, company in rows]
    return ApplicationList(items=items, total=total, page=page, limit=limit)


@router.patch("/{app_id}", response_model=Application)
def update_application(app_id: int, data: ApplicationUpdate, session: Session = Depends(db.get_session)):
    app = session.get(Application, app_id)
    if app is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"Application {app_id} not found")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Nothing to update")
    for key, value in changes.items():
        setattr(app, key, value)
    if data.status in JOB_STATUS_FOR:
        job = session.get(Job, app.job_id)
        if job:
            job.status = JOB_STATUS_FOR[data.status]
            session.add(job)
    session.add(app)
    session.commit()
    session.refresh(app)
    return app
