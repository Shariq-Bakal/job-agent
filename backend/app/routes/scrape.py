from fastapi import APIRouter, BackgroundTasks, HTTPException, status

from app import scraper
from app.config import settings
from app.schemas import ScrapeRequest

router = APIRouter(prefix="/scrape", tags=["scrape"])


@router.post("")
def start_scrape(background: BackgroundTasks, body: ScrapeRequest | None = None):
    """Start scraping in the background. 409 if a run is already going."""
    body = body or ScrapeRequest()
    searches = [s.strip()[:100] for s in (body.searches or settings.searches) if s.strip()]
    if not searches:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="No searches configured")
    if not scraper.try_start(len(searches)):
        raise HTTPException(status.HTTP_409_CONFLICT, detail="A scrape is already running")
    background.add_task(scraper.run_scrape, searches, body.max_minutes_per_search)
    return {"started": True, "searches": searches}


@router.get("/status")
def scrape_status():
    return scraper.get_status()
