"""Replies page: recruiter answers found by the inbox check, with AI answer drafts.
Answers are sent ONLY when you click Send (and DRY_RUN still applies)."""

import json
import smtplib
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlmodel import Session, func, select

from app import agent, db, inbox, mailer
from app.config import settings
from app.models import Application, Job, Reply
from app.schemas import ReplyEdit, ReplyList, ReplyOut

router = APIRouter(prefix="/replies", tags=["replies"])

SMTP_FACTORY = smtplib.SMTP  # tests replace this with a fake


def _out(session: Session, reply: Reply) -> ReplyOut:
    """One reply with its application and job (2 lookups: for single-reply routes)."""
    app = session.get(Application, reply.application_id)
    job = session.get(Job, app.job_id) if app else None
    return _reply_out(reply, app, job)


def _reply_out(reply: Reply, app: Application | None, job: Job | None) -> ReplyOut:
    return ReplyOut(
        reply=reply,
        problems=json.loads(reply.draft_problems or "[]"),
        to_email=app.email if app else reply.from_email,
        role=job.role if job else None,
        company=job.company if job else None,
    )


def _get(session: Session, reply_id: int) -> Reply:
    """The reply, or a 404 error."""
    reply = session.get(Reply, reply_id)
    if reply is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"Reply {reply_id} not found")
    return reply


@router.get("", response_model=ReplyList)
def list_replies(
    label: str | None = None,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    session: Session = Depends(db.get_session),
) -> ReplyList:
    """One page of replies, newest first. 4 queries, whatever the page size (was 2N+2)."""
    filters = [Reply.label == label] if label else []
    total = session.exec(select(func.count()).select_from(Reply).where(*filters)).one()
    rows = session.exec(
        select(Reply).where(*filters).order_by(Reply.id.desc()).offset((page - 1) * limit).limit(limit)
    ).all()
    app_ids = {r.application_id for r in rows}
    apps = {a.id: a for a in session.exec(select(Application).where(Application.id.in_(app_ids)))}
    job_ids = {a.job_id for a in apps.values()}
    jobs = {j.id: j for j in session.exec(select(Job).where(Job.id.in_(job_ids)))}
    items = []
    for reply in rows:
        app = apps.get(reply.application_id)
        items.append(_reply_out(reply, app, jobs.get(app.job_id) if app else None))
    return ReplyList(items=items, total=total)


@router.put("/{reply_id}", response_model=ReplyOut)
def edit_answer(reply_id: int, data: ReplyEdit, session: Session = Depends(db.get_session)) -> ReplyOut:
    """Save your edit of the AI answer and re-run the checks."""
    reply = _get(session, reply_id)
    if reply.draft_status == "sent":
        raise HTTPException(status.HTTP_409_CONFLICT, detail="This answer was already sent")
    try:
        problems = inbox.answer_checks(data.subject, data.body, agent.load_profile(), reply.body)
    except agent.ProfileError as exc:
        problems = [str(exc)]
    reply.draft_subject, reply.draft_body = data.subject, data.body
    reply.draft_problems, reply.draft_status = json.dumps(problems), "draft"
    session.add(reply)
    session.commit()
    session.refresh(reply)
    return _out(session, reply)


@router.post("/{reply_id}/send", response_model=ReplyOut)
def send_answer(reply_id: int, session: Session = Depends(db.get_session)) -> ReplyOut:
    """Send your answer now (only when you click Send; DRY_RUN only logs it)."""
    reply = _get(session, reply_id)
    if reply.draft_status == "sent":
        raise HTTPException(status.HTTP_409_CONFLICT, detail="This answer was already sent")
    if not (reply.draft_subject and reply.draft_body):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Write an answer first")
    msg = inbox.build_answer(reply, reply.draft_subject, reply.draft_body)
    if settings.DRY_RUN:
        mailer.log_dry_run("ANSWER", reply.from_email, msg["Subject"])
        reply.draft_status = "dry_run"
    else:
        if not (settings.GMAIL_ADDRESS and settings.GMAIL_APP_PASSWORD):
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, detail="GMAIL_ADDRESS and GMAIL_APP_PASSWORD are needed to send."
            )
        smtp = mailer.Mailer(settings.GMAIL_ADDRESS, settings.GMAIL_APP_PASSWORD, SMTP_FACTORY)
        try:
            smtp.send(msg)
        except smtplib.SMTPAuthenticationError as exc:
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY, detail="Gmail rejected the login. Check GMAIL_APP_PASSWORD."
            ) from exc
        except (smtplib.SMTPException, OSError) as exc:
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY, detail=f"Sending failed: {type(exc).__name__}"
            ) from exc
        finally:
            smtp.close()
        reply.draft_status = "sent"
    reply.answered_at = datetime.now(UTC)
    session.add(reply)
    session.commit()
    session.refresh(reply)
    return _out(session, reply)
