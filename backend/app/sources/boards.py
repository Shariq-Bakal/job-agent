"""Company career pages on Greenhouse, Lever and Ashby, through their official public job-board
APIs (no login). The list of companies is backend/data/company_boards.yaml: edit it freely.

Checked once a day, with a 1-3 second pause between two calls to the same website and
robots.txt respected (see common.Fetcher).
"""

import logging
from collections.abc import Callable
from pathlib import Path

import yaml

from app.sources.common import Fetcher, Listing, html_to_text, parse_date

log = logging.getLogger(__name__)

BOARDS_FILE = Path(__file__).resolve().parents[2] / "data" / "company_boards.yaml"

GREENHOUSE_URL = "https://boards-api.greenhouse.io/v1/boards/{board}/jobs"
LEVER_URL = "https://api.lever.co/v0/postings/{board}"
ASHBY_URL = "https://api.ashbyhq.com/posting-api/job-board/{board}"


def load_boards(path: Path | None = None) -> dict[str, list[dict]]:
    """{"greenhouse": [{"name": ..., "board": ..., "country": ...}], "lever": [...], "ashby": [...]}"""
    data = yaml.safe_load((path or BOARDS_FILE).read_text(encoding="utf-8")) or {}
    boards = {}
    for platform in ("greenhouse", "lever", "ashby"):
        entries = data.get(platform) or []
        boards[platform] = [e for e in entries if isinstance(e, dict) and e.get("board")]
    return boards


def _india(company: dict) -> bool:
    return str(company.get("country") or "").strip().lower() == "india"


def greenhouse_jobs(fetcher: Fetcher, company: dict) -> list[Listing]:
    data = fetcher.get(GREENHOUSE_URL.format(board=company["board"]), content="true").json()
    listings = []
    for job in data.get("jobs") or []:
        where = (job.get("location") or {}).get("name") or ""
        offices = ", ".join(o.get("name", "") for o in job.get("offices") or [] if o.get("name"))
        if offices and offices.lower() not in where.lower():
            where = f"{where} ({offices})" if where else offices
        listings.append(
            Listing(
                source="greenhouse",
                external_id=f"{company['board']}/{job.get('id')}",
                title=job.get("title") or "",
                company=company.get("name") or company["board"],
                url=job.get("absolute_url") or "",
                location=where,
                description=html_to_text(job.get("content")),
                india_company=_india(company),
                posted_at=parse_date(job.get("first_published") or job.get("updated_at")),
            )
        )
    return listings


def lever_jobs(fetcher: Fetcher, company: dict) -> list[Listing]:
    data = fetcher.get(LEVER_URL.format(board=company["board"]), mode="json").json()
    listings = []
    for job in data if isinstance(data, list) else []:
        categories = job.get("categories") or {}
        places = categories.get("allLocations") or [categories.get("location") or ""]
        where = ", ".join(p for p in places if p)
        if job.get("country") == "IN" and "india" not in where.lower():
            where = f"{where}, India" if where else "India"
        remote = job.get("workplaceType") == "remote"
        if remote and "remote" not in where.lower():
            where = f"Remote - {where}" if where else "Remote"
        sections = "\n\n".join(
            f"{s.get('text', '')}\n{html_to_text(s.get('content'))}" for s in job.get("lists") or []
        )
        description = "\n\n".join(
            part
            for part in (job.get("descriptionPlain"), sections, job.get("additionalPlain"))
            if part and part.strip()
        )
        listings.append(
            Listing(
                source="lever",
                external_id=f"{company['board']}/{job.get('id')}",
                title=job.get("text") or "",
                company=company.get("name") or company["board"],
                url=job.get("hostedUrl") or job.get("applyUrl") or "",
                location=where,
                description=description[:12_000],
                remote=remote,
                india_company=_india(company),
                posted_at=parse_date(job.get("createdAt")),
            )
        )
    return listings


def ashby_jobs(fetcher: Fetcher, company: dict) -> list[Listing]:
    data = fetcher.get(ASHBY_URL.format(board=company["board"])).json()
    listings = []
    for job in data.get("jobs") or []:
        if job.get("isListed") is False:
            continue
        places = [job.get("location") or ""] + [
            s.get("location", "") for s in job.get("secondaryLocations") or [] if isinstance(s, dict)
        ]
        where = ", ".join(dict.fromkeys(p for p in places if p))
        country = ((job.get("address") or {}).get("postalAddress") or {}).get("addressCountry") or ""
        if country and country.lower() not in where.lower():
            where = f"{where}, {country}" if where else country
        remote = bool(job.get("isRemote")) or job.get("workplaceType") == "Remote"
        if remote and "remote" not in where.lower():
            where = f"Remote - {where}" if where else "Remote"
        listings.append(
            Listing(
                source="ashby",
                external_id=f"{company['board']}/{job.get('id')}",
                title=job.get("title") or "",
                company=company.get("name") or company["board"],
                url=job.get("jobUrl") or job.get("applyUrl") or "",
                location=where,
                description=job.get("descriptionPlain") or html_to_text(job.get("descriptionHtml")),
                remote=remote,
                india_company=_india(company),
                posted_at=parse_date(job.get("publishedAt")),
            )
        )
    return listings


PLATFORM_READERS: dict[str, Callable[[Fetcher, dict], list[Listing]]] = {
    "greenhouse": greenhouse_jobs,
    "lever": lever_jobs,
    "ashby": ashby_jobs,
}


def _platform_source(platform: str) -> Callable[[Fetcher], list[Listing]]:
    """All companies of one platform. A company whose board is gone is logged and skipped."""

    def read_all(fetcher: Fetcher) -> list[Listing]:
        listings: list[Listing] = []
        for company in load_boards().get(platform, []):
            try:
                listings += PLATFORM_READERS[platform](fetcher, company)
            except Exception as exc:  # one moved / closed board must not stop the rest
                name = company["board"]
                log.warning("%s board %s skipped: %s: %s", platform, name, type(exc).__name__, exc)
        return listings

    return read_all


BOARD_SOURCES: dict[str, Callable[[Fetcher], list[Listing]]] = {
    platform: _platform_source(platform) for platform in PLATFORM_READERS
}
