"""Scraping routes: start a LinkedIn scrape in the background, see its progress."""

from fastapi import APIRouter, BackgroundTasks, HTTPException, status

from app import automation, db, scraper
from app.config import settings
from app.schemas import ScrapeRequest, ScrapeStarted, ScrapeStatusOut

MAX_SEARCH_CHARS = 100

router = APIRouter(prefix="/scrape", tags=["scrape"])


@router.post("", response_model=ScrapeStarted, status_code=status.HTTP_202_ACCEPTED)
def start_scrape(background: BackgroundTasks, body: ScrapeRequest | None = None) -> ScrapeStarted:
    """Start scraping in the background. 409 if a run is already going."""
    body = body or ScrapeRequest()
    searches = [s.strip()[:MAX_SEARCH_CHARS] for s in (body.searches or settings.searches) if s.strip()]
    if not searches:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="No searches configured")
    # the same LinkedIn rules as the scheduler: switch, 48 h pause, max 2 scrapes a day
    with db.new_session() as session:
        why_not = automation.start_linkedin_run(session, len(searches))
        if not why_not and not body.searches:
            searches = automation.searches_this_run(session)  # a long list is rotated
    if why_not:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=why_not[:1].upper() + why_not[1:])
    background.add_task(scraper.run_scrape, searches, body.max_minutes_per_search)
    return ScrapeStarted(started=True, searches=searches)


@router.get("/status", response_model=ScrapeStatusOut)
def scrape_status() -> dict:
    """Progress of the current (or last) scrape."""
    return scraper.get_status()
