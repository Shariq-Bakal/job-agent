"""Shared by every job source that is not LinkedIn: polite HTTP, the filters, de-duplication
and saving.

A source only turns a website's answer into Listing objects. ingest() then decides:
  - fails my filters            -> counted, not stored
  - same company + similar title as a job we have (any source, LinkedIn too) -> duplicate
  - recruiter email in the text -> a normal job (status new): the SAME pipeline as LinkedIn
                                   (AI writer, reviewer, gate, limits, MX check) emails it
  - no email                    -> status apply_manually, with the ORIGINAL apply link
Jobs are never applied to on a website, and never re-published: we only keep the link.
"""

import contextlib
import html
import logging
import random
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import httpx
from sqlmodel import Session, select

from app import gulf, scam
from app.config import settings
from app.dedupe import company_key, similar_titles
from app.filters import (
    allowed_place_found,
    detect_technologies,
    extract_emails,
    find_reject_word,
    min_years_required,
    normalize_text,
    role_problem,
    tags_text,
    text_hash,
    title_problem,
)
from app.models import Job, JobStatus, RawPost
from app.old_sent import emailed_by_old_script

log = logging.getLogger(__name__)

# No name or email in requests: a generic, honest client name.
USER_AGENT = "job-agent/1.0 (personal job search tool)"
ROBOTS_AGENT = "job-agent"
REQUEST_TIMEOUT = 30
PAUSE_SECONDS = (1.0, 3.0)  # random pause between two requests to the same website
MAX_DESCRIPTION_CHARS = 12_000
MAX_REASON_CHARS = 200
CAREER_PAGE_SOURCES = ("greenhouse", "lever", "ashby")
MAX_AGE_DAYS = 30  # older listings are usually filled already (some feeds keep 2-year-old jobs)


# ---------- the shape every source produces ----------


@dataclass
class Listing:
    source: str  # "greenhouse", "remoteok", "alert:naukri" ...
    external_id: str  # the website's own id (unique per source)
    title: str
    company: str
    url: str  # the ORIGINAL job / apply link
    location: str = ""  # as the website writes it: "Bengaluru, India", "Remote - APAC"
    description: str = ""  # plain text
    remote: bool = False
    india_company: bool = False  # a bare "Remote" counts as open to India
    posted_at: datetime | None = None
    email: str | None = None  # a recruiter email given outside the description (job alerts)
    years: int | None = None  # experience the website states ("0-3 yrs")

    @property
    def text(self) -> str:
        return f"{self.title}\n{self.description}"


@dataclass
class IngestCounts:
    found: int = 0  # listings the website returned
    known: int = 0  # seen on an earlier run (same source + id)
    rejected: int = 0  # failed my filters (not stored)
    duplicates: int = 0  # same company + similar title as a job we already have
    emailed: int = 0  # new jobs WITH a recruiter email: the pipeline drafts and sends them
    apply_manually: int = 0  # new jobs without an email: apply on the website
    reasons: dict[str, int] = field(default_factory=dict)  # why listings were rejected

    def add(self, other: "IngestCounts") -> None:
        for name in ("found", "known", "rejected", "duplicates", "emailed", "apply_manually"):
            setattr(self, name, getattr(self, name) + getattr(other, name))
        for reason, n in other.reasons.items():
            self.reasons[reason] = self.reasons.get(reason, 0) + n

    def as_dict(self) -> dict:
        top = sorted(self.reasons.items(), key=lambda kv: -kv[1])[:5]
        return {
            "found": self.found,
            "known": self.known,
            "rejected": self.rejected,
            "duplicates": self.duplicates,
            "emailed": self.emailed,
            "apply_manually": self.apply_manually,
            "top_reject_reasons": dict(top),
        }


# ---------- text helpers ----------

TAG_RE = re.compile(r"<[^>]+>")
BLOCK_TAG_RE = re.compile(r"<\s*(?:br|/p|/div|/li|/h\d|/tr)\b[^>]*>", re.IGNORECASE)
LI_RE = re.compile(r"<\s*li\b[^>]*>", re.IGNORECASE)
SPACES_RE = re.compile(r"[ \t\r\f\v]+")
BLANK_LINES_RE = re.compile(r"\n\s*\n\s*\n+")


def html_to_text(raw: str | None) -> str:
    """Job description HTML -> plain text with line breaks (some APIs escape the HTML twice)."""
    text = raw or ""
    if "&lt;" in text:
        text = html.unescape(text)
    text = LI_RE.sub("\n- ", BLOCK_TAG_RE.sub("\n", text))
    text = html.unescape(TAG_RE.sub(" ", text))
    text = SPACES_RE.sub(" ", text)
    text = "\n".join(line.strip() for line in text.splitlines())
    return BLANK_LINES_RE.sub("\n\n", text).strip()[:MAX_DESCRIPTION_CHARS]


# ---------- the filters (same rules as LinkedIn, on structured fields) ----------

REMOTE_RE = re.compile(r"\b(?:remote|work from home|wfh|anywhere|distributed)\b", re.IGNORECASE)
# A remote job is mine only when it is open to India.
OPEN_TO_INDIA_RE = re.compile(
    r"\b(?:india|worldwide|world\s*wide|anywhere|global(?:ly)?|apac|asia|asia[- ]pacific|"
    r"international|all countries|any country|any location|everywhere)\b",
    re.IGNORECASE,
)
INDIA_RE = re.compile(r"\bindia\b", re.IGNORECASE)
# What is left of "Remote" / "Fully Remote (Full-time)" once the remote words are removed.
BARE_REMOTE_LEFTOVER_RE = re.compile(
    r"\b(?:remote|fully|full[- ]?time|first|only|work from home|wfh|job|position|role|ok|friendly)\b|100%",
    re.IGNORECASE,
)
REMOTE_WORDS = {"remote", "wfh", "work from home", "anywhere"}


def location_problem(listing: Listing, allowed: list[str]) -> str | None:
    """None if the place is one of mine: an allowed city, or remote AND open to India."""
    where = normalize_text(listing.location).strip()
    cities = [p for p in allowed if p not in REMOTE_WORDS]
    if cities and allowed_place_found(where, cities):
        return None
    remote_ok = "remote" in allowed
    if listing.remote or REMOTE_RE.search(where):
        if not remote_ok:
            return f"remote, but remote is not in my locations: {where or 'remote'}"
        if OPEN_TO_INDIA_RE.search(where):
            return None
        leftover = re.sub(r"[\s,()|:;./\-–]+", " ", BARE_REMOTE_LEFTOVER_RE.sub(" ", where)).strip()
        if not leftover and listing.india_company:
            return None  # "Remote" at a company that hires in India
        return f"remote, not open to India: {where or 'region not given'}"[:MAX_REASON_CHARS]
    if INDIA_RE.fullmatch(where.strip(" ,.")):
        # "India" with no city: decide from the description (an allowed city, or remote)
        if allowed_place_found(listing.description, allowed):
            return None
        return "India, but no city or remote mentioned"
    return f"onsite outside my locations: {where or 'location not given'}"[:MAX_REASON_CHARS]


# Website titles only (LinkedIn's rules are unchanged): senior levels the shared reject words
# miss, and engineering roles that are not on my stack.
SOURCE_TITLE_REJECT_RE = re.compile(
    r"\b(?:staff|director|head of|vp|member of technical staff|network|security|devsecops|secops|"
    r"finops|data engineer\w*|data infrastructure|data platform|analytics|kernels?|inference|"
    r"sdet|in test|qa|ci engineer|site reliability|infrastructure|ml|machine learning|"
    r"ai training|fraud|forward[- ]deployed|deployment engineer|solutions? engineer|support)\b",
    re.IGNORECASE,
)


def listing_problem(listing: Listing) -> str | None:
    """The first failing check, or None. Same rules as LinkedIn posts: developer role on my
    stack, no senior / lead / wrong stack, at most MAX_YEARS_EXPERIENCE years, my locations."""
    title = normalize_text(listing.title)
    if not title.strip():
        return "no title"
    # company career pages list only open jobs, however old: no age limit there
    too_old = listing.posted_at and listing.posted_at < datetime.now(UTC) - timedelta(days=MAX_AGE_DAYS)
    if too_old and listing.source not in CAREER_PAGE_SOURCES:
        return f"older than {MAX_AGE_DAYS} days"
    if scam_reason := scam.reject_reason(listing.text):
        return scam_reason[:MAX_REASON_CHARS]
    if listing_country(listing):
        return gulf_listing_problem(listing, title)
    if problem := title_problem(title):
        return problem[:MAX_REASON_CHARS]
    if word := find_reject_word(title):
        return f"reject word: {word}"
    if match := SOURCE_TITLE_REJECT_RE.search(title):
        return f"not my kind of role: {match.group(0)}"
    years = listing.years if listing.years is not None else min_years_required(listing.description)
    if years is not None and years > settings.MAX_YEARS_EXPERIENCE:
        return f"needs {years}+ years (max {settings.MAX_YEARS_EXPERIENCE})"
    if problem := role_problem(listing.text, role=title):
        return problem[:MAX_REASON_CHARS]
    if not detect_technologies(listing.text):
        return "no matching technology"
    return location_problem(listing, settings.allowed_locations)


def listing_country(listing: Listing) -> str | None:
    """Gulf mode: the Gulf country of an onsite listing (from its location, or from the text
    when no location is given), else None."""
    if not settings.GULF_MODE or listing.remote:
        return None
    where = normalize_text(listing.location).strip()
    if where:
        return None if allowed_place_found(where, settings.allowed_locations) else gulf.gulf_country(where)
    return gulf.gulf_country(listing.text) if gulf.is_gulf_onsite(listing.text) else None


def gulf_listing_problem(listing: Listing, title: str) -> str | None:
    """A Gulf job: no senior levels, at most MAX_YEARS_EXPERIENCE years, a computer job (tier
    1-3). Not limited to my stack: IT and office computer jobs count too."""
    if word := find_reject_word(title):
        return f"reject word: {word}"
    years = listing.years if listing.years is not None else min_years_required(listing.description)
    if years is not None and years > settings.MAX_YEARS_EXPERIENCE:
        return f"needs {years}+ years (max {settings.MAX_YEARS_EXPERIENCE})"
    if problem := gulf.gulf_role_problem(title, listing.text):
        return problem[:MAX_REASON_CHARS]
    return None


# ---------- recruiter email ----------

# Addresses that are not a recruiter: privacy, legal, accessibility, the job board itself ...
NOT_RECRUITER_LOCAL_RE = re.compile(
    r"^(?:privacy|dpo|gdpr|data[._-]?protection|legal|security|support|help|helpdesk|info|contact|"
    r"press|media|pr|accessibility|accommodations?|ada|eeo|compliance|abuse|billing|sales|"
    r"marketing|partners?|investors?|ir|feedback|webmaster|admin|team|office|accounts?|finance|"
    r"disability|reasonable[._-]?accommodations?|candidate[._-]?accommodations?|accessible\w*|"
    r"securityreporting)(?:[._-].*)?$",
    re.IGNORECASE,
)
BOARD_DOMAINS = (
    "greenhouse.io", "lever.co", "ashbyhq.com", "himalayas.app", "remoteok.com", "remoteok.io",
    "remotive.com", "remotive.io", "jobicy.com", "weworkremotely.com", "linkedin.com",
    "naukri.com", "instahyre.com", "wellfound.com", "angel.co", "cutshort.io",
)  # fmt: skip
RECRUITER_LOCAL_RE = re.compile(r"hr|career|job|talent|recruit|hiring|people|apply|resume|cv", re.IGNORECASE)


# An address only counts when the text around it asks for applications ("send your CV to ...").
# Career pages are full of other addresses: accommodation, fraud reports, general questions.
APPLY_CONTEXT_RE = re.compile(
    r"\b(?:send|share|e-?mail|mail|forward|submit|drop)\b[^.\n]{0,40}\b(?:cv|resume|résumé|"
    r"application|profile|portfolio)s?\b|\bapply\b[^.\n]{0,30}\b(?:by|via|through|at|to)\b[^.\n]{0,15}"
    r"\be-?mail|\b(?:cv|resume|résumé)s?\b[^.\n]{0,30}\bto\b|\binterested\b[^.\n]{0,40}\b(?:email|write|reach)",
    re.IGNORECASE,
)
NOT_APPLY_CONTEXT_RE = re.compile(
    r"accommodat|disabilit|accessib|fraud|scam|phishing|security|privacy|personal data|gdpr|"
    r"equal opportunit|report\b|suspicious|impersonat|questions?\b|inquir",
    re.IGNORECASE,
)
CONTEXT_CHARS = 160  # how far before the address we look


def _sentence_before(text: str, email: str) -> str:
    i = text.lower().find(email)
    if i < 0:
        return ""
    before = text[max(0, i - CONTEXT_CHARS) : i]
    start = max(before.rfind(". "), before.rfind("\n"))  # the sentence the address is in
    return before[start + 1 :] if start >= 0 else before


def recruiter_email(text: str) -> str | None:
    """A recruiter / HR address the post asks you to send applications to, or None.
    privacy@, legal@, accommodation or fraud-report addresses are never used."""
    text = normalize_text(text)
    for email in extract_emails(text):
        local, domain = email.split("@", 1)
        if NOT_RECRUITER_LOCAL_RE.match(local) or domain.endswith(BOARD_DOMAINS):
            continue
        context = _sentence_before(text, email)
        if APPLY_CONTEXT_RE.search(context) and not NOT_APPLY_CONTEXT_RE.search(context):
            return email
    return None


# ---------- de-duplication + saving ----------


def find_duplicate(session: Session, company: str | None, title: str | None) -> Job | None:
    """A job we already have (any source, LinkedIn too) at the same company with a similar title."""
    key = company_key(company)
    if not key:
        return None
    same_company = session.exec(select(Job).where(Job.company_key == key)).all()
    return next((job for job in same_company if similar_titles(job.role, title)), None)


def _post_text(listing: Listing) -> str:
    """What the AI writer reads: the listing written out like a post, with the original link."""
    parts = [
        f"Hiring: {listing.title} at {listing.company}",
        f"Location: {listing.location or ('Remote' if listing.remote else 'not given')}",
        "",
        listing.description,
        "",
        f"Apply: {listing.url}",
    ]
    if listing.email and listing.email not in listing.description:
        parts.append(f"Email: {listing.email}")
    return "\n".join(parts)


def _raw_post(session: Session, listing: Listing) -> RawPost:
    text = _post_text(listing)
    h = text_hash(text)
    raw = session.exec(select(RawPost).where(RawPost.text_hash == h)).first()
    if raw is None:
        raw = RawPost(text=text, text_hash=h, author=listing.company, post_url=listing.url)
        session.add(raw)
        session.flush()
    return raw


def ingest(session: Session, listings: list[Listing]) -> IngestCounts:
    """Filter, de-duplicate and save listings. Returns what happened, for the run log."""
    counts = IngestCounts(found=len(listings))
    seen_ids: set[tuple[str, str]] = set()
    for listing in listings:
        ident = (listing.source, str(listing.external_id))
        known = session.exec(select(Job).where(Job.source == ident[0], Job.external_id == ident[1])).first()
        if ident in seen_ids or known:
            if known and known.posted_at is None and listing.posted_at:
                known.posted_at = _utc(listing.posted_at)  # saved before dates were kept
                session.add(known)
            counts.known += 1
            continue
        seen_ids.add(ident)
        if reason := listing_problem(listing):
            counts.rejected += 1
            short = reason.split(":")[0]
            counts.reasons[short] = counts.reasons.get(short, 0) + 1
            continue
        if find_duplicate(session, listing.company, listing.title):
            counts.duplicates += 1
            continue
        email = listing.email or recruiter_email(listing.description)
        if email and (
            session.exec(select(Job.id).where(Job.email == email)).first()
            or emailed_by_old_script(session, email)
        ):
            counts.duplicates += 1  # this recruiter already has a job from us
            continue
        session.add(_new_job(session, listing, email))
        session.flush()  # the next listing's duplicate check sees this one
        if email:
            counts.emailed += 1
        else:
            counts.apply_manually += 1
    session.commit()
    return counts


def _utc(when: datetime | None) -> datetime | None:
    """SQLite keeps no time zone: store every date as UTC ("-04:00" dates would be off)."""
    return when.astimezone(UTC) if when and when.tzinfo else when


def _new_job(session: Session, listing: Listing, email: str | None) -> Job:
    techs = detect_technologies(listing.text)
    years = listing.years if listing.years is not None else min_years_required(listing.description)
    job = Job(
        source=listing.source,
        external_id=str(listing.external_id),
        apply_url=listing.url,
        posted_at=_utc(listing.posted_at),
        role=listing.title[:200],
        company=listing.company[:200],
        company_key=company_key(listing.company),
        location=(listing.location or ("Remote" if listing.remote else None)),
        technology=", ".join(techs) or None,
        min_years=years,
        tags=tags_text(listing.text),
        author_name=listing.company[:200],
    )
    if country := listing_country(listing):
        job.country, job.gulf_tier = country, gulf.gulf_tier(listing.title, listing.text)
        job.tags = scam.add_tags(job.tags, [gulf.salary_tag(listing.text, country) or ""])
    job.tags = scam.add_tags(job.tags, scam.warnings(listing.text, listing.company, email))
    if email:
        # the LinkedIn pipeline needs the post text: the writer reads it, the AI checks it again
        job.email, job.email_domain = email, email.split("@", 1)[1]
        job.raw_post_id = _raw_post(session, listing).id
        job.status = JobStatus.new
    else:
        job.status = JobStatus.apply_manually
    return job


# ---------- polite HTTP ----------


@dataclass
class RobotsRules:
    rules: list[tuple[bool, str]]  # (allow?, path pattern)
    crawl_delay: float = 0.0

    def allows(self, path: str) -> bool:
        """Google's rules: the longest matching pattern wins; on a tie, allow."""
        best: tuple[int, bool] | None = None
        for allow, pattern in self.rules:
            if pattern and _robots_match(pattern, path):
                candidate = (len(pattern), allow)
                if best is None or candidate[0] > best[0] or (candidate[0] == best[0] and allow):
                    best = candidate
        return best is None or best[1]


def _robots_match(pattern: str, path: str) -> bool:
    """robots.txt patterns: '*' is any text, a final '$' is the end of the path."""
    anchored = pattern.endswith("$")
    body = re.escape(pattern.rstrip("$")).replace(r"\*", ".*")
    return re.match(body + ("$" if anchored else ""), path) is not None


def parse_robots(text: str, agent: str = ROBOTS_AGENT) -> RobotsRules:
    """The group for our agent name if there is one, else the '*' group."""
    groups: list[tuple[list[str], list[tuple[bool, str]], float]] = []
    agents: list[str] = []
    rules: list[tuple[bool, str]] = []
    delay = 0.0
    last_was_agent = False
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, value = (part.strip() for part in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if not last_was_agent and agents:
                groups.append((agents, rules, delay))
                agents, rules, delay = [], [], 0.0
            agents.append(value.lower())
            last_was_agent = True
            continue
        last_was_agent = False
        if key in ("allow", "disallow"):
            rules.append((key == "allow", value))
        elif key == "crawl-delay":
            with contextlib.suppress(ValueError):
                delay = float(value)
    if agents:
        groups.append((agents, rules, delay))
    for wanted in (agent.lower(), "*"):
        for names, group_rules, group_delay in groups:
            if wanted in names:
                return RobotsRules(group_rules, group_delay)
    return RobotsRules([])


class RobotsBlockedError(Exception):
    """robots.txt doesn't allow this URL: we don't fetch it."""


class Fetcher:
    """GET with a generic User-Agent, robots.txt respected, and a random pause between two
    requests to the same website. One instance per run."""

    def __init__(
        self, client: httpx.Client | None = None, pause: tuple[float, float] = PAUSE_SECONDS
    ) -> None:
        self.client = client or httpx.Client(
            headers={"User-Agent": USER_AGENT, "Accept": "application/json, application/xml, text/xml, */*"},
            timeout=REQUEST_TIMEOUT,
            follow_redirects=True,
        )
        self.pause = pause
        self._robots: dict[str, RobotsRules] = {}
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def close(self) -> None:
        self.client.close()

    def robots(self, base: str) -> RobotsRules:
        if base not in self._robots:
            try:
                response = self.client.get(f"{base}/robots.txt")
            except httpx.HTTPError as exc:
                raise RobotsBlockedError(f"robots.txt of {base} unreachable: {type(exc).__name__}") from exc
            if response.status_code >= 500:
                raise RobotsBlockedError(f"robots.txt of {base} answered {response.status_code}")
            # 4xx: no robots.txt -> everything allowed
            ok = response.status_code < 400
            self._robots[base] = parse_robots(response.text) if ok else RobotsRules([])
        return self._robots[base]

    def get(self, url: str, **params: str | int) -> httpx.Response:
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        rules = self.robots(base)
        path = parts.path or "/"
        query = str(httpx.QueryParams(params)) if params else parts.query
        if not rules.allows(path + (f"?{query}" if query else "")):
            raise RobotsBlockedError(f"robots.txt disallows {url}")
        self._wait(base, rules.crawl_delay)
        response = self.client.get(url, params=params or None)
        response.raise_for_status()
        return response

    def _wait(self, base: str, crawl_delay: float) -> None:
        with self._lock:
            gap = max(random.uniform(*self.pause), crawl_delay)
            last = self._last.get(base)
            if last is not None:
                wait = last + gap - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
            self._last[base] = time.monotonic()


def parse_date(value: str | float | None) -> datetime | None:
    """ISO text, epoch seconds or epoch milliseconds -> aware datetime (None if unreadable)."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, str) and value.strip().isdigit():
            value = int(value.strip())
        if isinstance(value, int | float):
            seconds = value / 1000 if value > 10**11 else value
            return datetime.fromtimestamp(seconds, UTC)
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except (ValueError, OverflowError, OSError):
        return None
