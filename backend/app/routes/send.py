"""Sending routes: start the queue, see progress, stop it."""

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlmodel import Session

from app import db, mailer
from app.schemas import SendStarted, SendStatusOut, SendStopped

router = APIRouter(prefix="/send", tags=["send"])


@router.post("/queue", response_model=SendStarted, status_code=status.HTTP_202_ACCEPTED)
def queue_approved(background: BackgroundTasks) -> SendStarted:
    """Send all approved jobs in the background (DRY_RUN only logs what it would send)."""
    try:
        mailer.check_config()
    except mailer.SendConfigError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if not mailer.try_start():
        raise HTTPException(status.HTTP_409_CONFLICT, detail="The send queue is already running")
    background.add_task(mailer.run_queue)
    return SendStarted(started=True, dry_run=mailer.settings.DRY_RUN)


@router.get("/status", response_model=SendStatusOut)
def send_status(session: Session = Depends(db.get_session)) -> dict:
    """Progress of the send run, plus today's count and limit."""
    return mailer.get_status(session)


@router.post("/stop", response_model=SendStopped)
def stop_queue() -> SendStopped:
    """Stops after the current email (also cuts the delay short)."""
    mailer.stop_event.set()
    return SendStopped(stopping=mailer.status.running)
