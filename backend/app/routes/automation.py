"""Dashboard controls for the scheduler: status, on/off, Run now, resume after a safety stop."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import Session

from app import automation, db
from app.schemas import EnableRequest, ResumeRequest

router = APIRouter(prefix="/automation", tags=["automation"])


@router.get("")
def get_automation(session: Session = Depends(db.get_session)):
    return automation.get_status(session)


@router.post("/enabled")
def set_enabled(body: EnableRequest, session: Session = Depends(db.get_session)):
    automation.set_enabled(body.enabled)
    return automation.get_status(session)


@router.post("/run-now", status_code=status.HTTP_202_ACCEPTED)
def run_now():
    if not automation.run_now():
        raise HTTPException(status.HTTP_409_CONFLICT, detail="A run is already in progress")
    return {"started": True}


@router.post("/resume")
def resume(body: ResumeRequest, session: Session = Depends(db.get_session)):
    automation.resume(body.what)
    return automation.get_status(session)
