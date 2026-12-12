"""Remote job boards with public APIs / feeds: Himalayas, RemoteOK, Remotive, Jobicy and
We Work Remotely (RSS). Each function returns Listings; ingest() filters and saves them.

Every board asks for a link back to the original job: we always keep the board's own URL and
never re-publish the jobs anywhere.
"""

import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import datetime
from email.utils import parsedate_to_datetime

from app.sources.common import Fetcher, Listing, html_to_text, parse_date

HIMALAYAS_URL = "https://himalayas.app/jobs/api/search"
HIMALAYAS_QUERIES = ("react", "node", "full stack", "mern", "javascript", "frontend")
# Only the first page of each search: Himalayas' robots.txt disallows "&page=" URLs.

REMOTEOK_URL = "https://remoteok.com/api"

# Remotive allows at most 4 calls a day: ONE call per run, runs every 6 hours.
# NOT in REMOTE_SOURCES below: remotive.com/robots.txt says "Disallow: /api/*" for every
# robot (checked 2026-12-12), so we respect that. Add it back if their robots.txt changes.
REMOTIVE_URL = "https://remotive.com/api/remote-jobs"

JOBICY_URL = "https://jobicy.com/api/jobs"
JOBICY_GEOS = ("apac", "india")

WWR_FEEDS = (
    "https://weworkremotely.com/categories/remote-full-stack-programming-jobs.rss",
    "https://weworkremotely.com/categories/remote-back-end-programming-jobs.rss",
    "https://weworkremotely.com/categories/remote-front-end-programming-jobs.rss",
)


def himalayas(fetcher: Fetcher) -> list[Listing]:
    """Search jobs open to India (that includes worldwide ones). An empty
    locationRestrictions list means 'anywhere'."""
    found: dict[str, Listing] = {}
    for query in HIMALAYAS_QUERIES:
        for job in fetcher.get(HIMALAYAS_URL, q=query, country="India").json().get("jobs") or []:
            guid = job.get("guid") or job.get("applicationLink")
            if guid and guid not in found:
                found[guid] = _himalayas_listing(job, guid)
    return list(found.values())


def _himalayas_listing(job: dict, guid: str) -> Listing:
    places = job.get("locationRestrictions") or []
    if not places:
        where = "Remote - Worldwide"
    elif "India" in places:
        where = "Remote - India"
    else:
        where = "Remote - " + ", ".join(places[:5])
    return Listing(
        source="himalayas",
        external_id=guid,
        title=job.get("title") or "",
        company=job.get("companyName") or "",
        url=job.get("applicationLink") or guid,
        location=where,
        description=html_to_text(job.get("description") or job.get("excerpt")),
        remote=True,
        posted_at=parse_date(job.get("pubDate")),
    )


def remoteok(fetcher: Fetcher) -> list[Listing]:
    """One call: the newest ~100 jobs. The first element is the legal notice, not a job."""
    data = fetcher.get(REMOTEOK_URL).json()
    listings = []
    for job in data:
        if not isinstance(job, dict) or "id" not in job or "position" not in job:
            continue
        listings.append(
            Listing(
                source="remoteok",
                external_id=str(job["id"]),
                title=job.get("position") or "",
                company=job.get("company") or "",
                url=job.get("url") or job.get("apply_url") or "",
                location=f"Remote - {job.get('location') or 'region not given'}",
                description=html_to_text(job.get("description")),
                remote=True,
                posted_at=parse_date(job.get("epoch") or job.get("date")),
            )
        )
    return listings


def remotive(fetcher: Fetcher) -> list[Listing]:
    data = fetcher.get(REMOTIVE_URL, category="software-dev").json()
    return [
        Listing(
            source="remotive",
            external_id=str(job["id"]),
            title=job.get("title") or "",
            company=job.get("company_name") or "",
            url=job.get("url") or "",
            location=f"Remote - {job.get('candidate_required_location') or 'region not given'}",
            description=html_to_text(job.get("description")),
            remote=True,
            posted_at=parse_date(job.get("publication_date")),
        )
        for job in data.get("jobs") or []
        if job.get("id")
    ]


def jobicy(fetcher: Fetcher) -> list[Listing]:
    found: dict[str, Listing] = {}
    for geo in JOBICY_GEOS:
        data = fetcher.get(JOBICY_URL, count=50, geo=geo, industry="engineering").json()
        for job in data.get("jobs") or []:
            ident = str(job.get("id") or "")
            if ident and ident not in found:
                found[ident] = Listing(
                    source="jobicy",
                    external_id=ident,
                    title=job.get("jobTitle") or "",
                    company=job.get("companyName") or "",
                    url=job.get("url") or "",
                    location=f"Remote - {job.get('jobGeo') or 'region not given'}",
                    description=html_to_text(job.get("jobDescription") or job.get("jobExcerpt")),
                    remote=True,
                    posted_at=parse_date(job.get("pubDate")),
                )
    return list(found.values())


def weworkremotely(fetcher: Fetcher) -> list[Listing]:
    """Three RSS feeds. An item title is 'Company: Job title'."""
    found: dict[str, Listing] = {}
    for feed in WWR_FEEDS:
        root = ET.fromstring(fetcher.get(feed).content)
        for item in root.iter("item"):
            link = (item.findtext("link") or item.findtext("guid") or "").strip()
            if not link or link in found:
                continue
            company, _, title = (item.findtext("title") or "").partition(": ")
            if not title:
                company, title = "", company
            region = (item.findtext("region") or "").strip() or "region not given"
            found[link] = Listing(
                source="weworkremotely",
                external_id=link,
                title=title.strip(),
                company=company.strip(),
                url=link,
                location=f"Remote - {region}",
                description=html_to_text(item.findtext("description")),
                remote=True,
                posted_at=_rss_date(item.findtext("pubDate")),
            )
    return list(found.values())


def _rss_date(value: str | None) -> datetime | None:
    try:
        return parsedate_to_datetime(value) if value else None
    except (TypeError, ValueError):
        return None


REMOTE_SOURCES: dict[str, Callable[[Fetcher], list[Listing]]] = {
    "himalayas": himalayas,
    "remoteok": remoteok,
    "jobicy": jobicy,
    "weworkremotely": weworkremotely,
}
