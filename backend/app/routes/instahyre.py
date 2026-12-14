"""Dashboard controls for the Instahyre clicker: status, ON/OFF, DRY-RUN, dry run now, resume."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import Session

from app import automation, db, instahyre
from app.schemas import EnableRequest, InstahyreOut, RunStarted

router = APIRouter(prefix="/instahyre", tags=["instahyre"])


def _status(session: Session) -> dict:
    return instahyre.get_status(session, automation.scheduler)


@router.get("", response_model=InstahyreOut)
def get_instahyre(session: Session = Depends(db.get_session)) -> dict:
    """Switch, dry-run mode, today's count, pause and the last actions."""
    return _status(session)


@router.post("/enabled", response_model=InstahyreOut)
def set_enabled(body: EnableRequest, session: Session = Depends(db.get_session)) -> dict:
    """The clicker's ON/OFF switch (OFF by default)."""
    instahyre.set_on(body.enabled)
    return _status(session)


@router.post("/dry-run", response_model=InstahyreOut)
def set_dry_run(body: EnableRequest, session: Session = Depends(db.get_session)) -> dict:
    """DRY-RUN mode (ON by default): only log what it WOULD click."""
    instahyre.set_dry_run(body.enabled)
    return _status(session)


@router.post("/dry-run-now", response_model=RunStarted, status_code=status.HTTP_202_ACCEPTED)
def dry_run_now() -> RunStarted:
    """One dry run now, in the background (same hours, pause and once-a-day rules)."""
    if why := instahyre.start_dry_run_now():
        raise HTTPException(status.HTTP_409_CONFLICT, detail=why[:1].upper() + why[1:])
    return RunStarted(started=True)


@router.post("/resume", response_model=InstahyreOut)
def resume(session: Session = Depends(db.get_session)) -> dict:
    """End the 7-day pause early (after you checked Instahyre in your own browser)."""
    instahyre.resume()
    return _status(session)
