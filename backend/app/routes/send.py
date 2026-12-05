"""Sending routes: start the queue, see progress, stop it."""

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlmodel import Session

from app import db, mailer

router = APIRouter(prefix="/send", tags=["send"])


@router.post("/queue")
def queue_approved(background: BackgroundTasks):
    """Send all approved jobs in the background (DRY_RUN prints instead)."""
    try:
        mailer.check_config()
    except mailer.SendConfigError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc))
    if not mailer.try_start():
        raise HTTPException(status.HTTP_409_CONFLICT, detail="The send queue is already running")
    background.add_task(mailer.run_queue)
    return {"started": True, "dry_run": mailer.settings.DRY_RUN}


@router.get("/status")
def send_status(session: Session = Depends(db.get_session)):
    return mailer.get_status(session)


@router.post("/stop")
def stop_queue():
    """Stops after the current email (also cuts the delay short)."""
    mailer.stop_event.set()
    return {"stopping": mailer.status.running}
