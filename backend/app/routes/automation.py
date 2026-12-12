"""Dashboard controls for the scheduler: status, on/off, Run now, resume after a safety stop."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import Session

from app import automation, db
from app.schemas import AutomationOut, EnableRequest, ResumeRequest, RunStarted

router = APIRouter(prefix="/automation", tags=["automation"])


@router.get("", response_model=AutomationOut)
def get_automation(session: Session = Depends(db.get_session)) -> dict:
    """Scheduler state, safety pauses, the last runs and notifications."""
    return automation.get_status(session)


@router.post("/enabled", response_model=AutomationOut)
def set_enabled(body: EnableRequest, session: Session = Depends(db.get_session)) -> dict:
    """Turn the scheduler on or off."""
    automation.set_enabled(body.enabled)
    return automation.get_status(session)


@router.post("/linkedin", response_model=AutomationOut)
def set_linkedin(body: EnableRequest, session: Session = Depends(db.get_session)) -> dict:
    """The LinkedIn scraping switch (separate from Automatic mode)."""
    automation.set_linkedin_enabled(body.enabled)
    return automation.get_status(session)


@router.post("/run-now", response_model=RunStarted, status_code=status.HTTP_202_ACCEPTED)
def run_now() -> RunStarted:
    """Start one full cycle now, in the background."""
    if not automation.run_now():
        raise HTTPException(status.HTTP_409_CONFLICT, detail="A run is already in progress")
    return RunStarted(started=True)


@router.post("/resume", response_model=AutomationOut)
def resume(body: ResumeRequest, session: Session = Depends(db.get_session)) -> dict:
    """Clear a safety pause (scraping or sending)."""
    automation.resume(body.what)
    return automation.get_status(session)
