"""LinkedIn post scraper (Playwright).

Reuses the ideas that worked in the old extractor: the search URL (past 24 h,
newest first), the "see more" expander scoped to posts, the JavaScript that
reads posts, and scrolling the real results container.

Less wasted work, same human-like pauses (one search at a time):
  - a search stops once it reaches posts the last successful run already covered;
  - it waits for the first post instead of a fixed pause after loading.
Never stuck: every call into the page has a timeout, a search gets at most 4 minutes, and a
run stops (with a warning) after 3 searches timed out, because LinkedIn is then throttling.

One-time login:   python -m app.scraper --login
Check the login:  python -m app.scraper --check-login
"""

import argparse
import logging
import random
import re
import shutil
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlparse

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, select

from app import db, display, notify, scam
from app.config import settings
from app.filters import FilterResult, evaluate_post, tags_text, text_hash
from app.models import AppState, Job, JobStatus, RawPost
from app.old_sent import OLD_SCRIPT_REASON, old_script_emails

if TYPE_CHECKING:
    from playwright.sync_api import BrowserContext, Page, Playwright, PlaywrightContextManager

log = logging.getLogger(__name__)

Sleep = Callable[[float], None]
CoverageCheck = Callable[[list[dict]], list[bool]]
PAGE_TIMEOUT_MS = 30_000  # same 30 s default as the old code
PAGE_SETTLE_SECONDS = 3  # check_login: LinkedIn may redirect a logged-out visitor after loading
SCROLL_PIXELS = 1200
SCROLL_PAUSE_SECONDS = (4, 10)  # gentle: a random pause between scrolls
SEARCH_PAUSE_SECONDS = (90, 240)  # gentle: a random 1.5-4 minute pause between searches
IDLE_SECONDS = 30  # stop a search when nothing new appeared for this long
MAX_ERROR_CHARS = 500

# Stop a search early once this many posts in a row were already covered by an earlier run.
STOP_AFTER_COVERED = 3
# LinkedIn rounds ages down ("9m" = 9-10 minutes), so a post counts as older than the last
# run only if it is older by at least this much.
COVERED_MARGIN = timedelta(minutes=10)
# AppState key + search term -> when the last successful run of that search started (ISO, UTC).
LAST_OK_KEY = "scrape_last_ok:"
# page.evaluate has no timeout, so every call into the page goes through _run_js, which has one.
JS_TIMEOUT_MS = 30_000
MAX_SEARCH_SECONDS = 4 * 60  # a frozen page can't hold a search longer than this
MAX_TIMEOUTS_PER_RUN = 3  # then LinkedIn is throttling us: stop this run and warn
POSTS_SELECTOR = '[data-testid="expandable-text-box"], .feed-shared-update-v2__description'
# The age LinkedIn shows next to the author: "9m", "3h", "1d", "2w", "1mo", "1yr".
AGE_RE = re.compile(r"^(\d+)\s?(mo|yr|m|h|d|w)\b")
AGE_UNIT_SECONDS = {"m": 60, "h": 3600, "d": 86_400, "w": 604_800, "mo": 2_592_000, "yr": 31_536_000}

LINKEDIN_FEED = "https://www.linkedin.com/feed/"
LINKEDIN_LOGIN = "https://www.linkedin.com/login"
# /checkpoint/challenge is where LinkedIn shows its captcha / "verify it's you" page.
LOGGED_OUT_MARKERS = ("/login", "/authwall", "/checkpoint", "/uas/login", "signup", "captcha")

# ---------- JavaScript that runs inside the LinkedIn page ----------

# Click only the "see more" button inside each post, never the top-nav "More" menu.
EXPAND_JS = """
() => {
  let clicked = 0;
  document.querySelectorAll(
    'button[data-testid="expandable-text-button"], button.feed-shared-inline-show-more-text__button'
  ).forEach(btn => {
    if (!btn.closest('article, .feed-shared-update-v2, [data-urn], [data-id]')) return;
    if ((btn.innerText || '').toLowerCase().includes('more')) { btn.click(); clicked++; }
  });
  return clicked;
}
"""

# Read every visible post: text, author (name + profile link), headline, a link to the post,
# and its age ("3h"). Current layout: each post is a [role="listitem"]; older: article/[data-urn].
EXTRACT_JS = """
() => {
  const posts = [];
  document.querySelectorAll('[data-testid="expandable-text-box"], .feed-shared-update-v2__description')
    .forEach(box => {
      const text = (box.innerText || '').trim();
      if (text.length < 50) return;
      const card = box.closest('[role="listitem"], article, [data-urn], .feed-shared-update-v2');
      let author = '', authorUrl = '', headline = '', url = '';
      if (card) {
        for (const a of card.querySelectorAll('a[href*="/in/"], a[href*="/company/"]')) {
          if (box.contains(a)) break;  // a link inside the post text is not the author
          const span = a.querySelector('span[aria-hidden="true"]');
          // "Asha Rao\\n• 3rd+" -> "Asha Rao"
          const name = ((span && span.innerText) || a.innerText || '').split('\\n')[0].split(' • ')[0].trim();
          if (name) { author = name; authorUrl = a.href.split('?')[0]; break; }
        }
        const desc = card.querySelector(
          '.update-components-actor__description, .feed-shared-actor__description');
        if (desc) headline = desc.innerText.trim();
        const urn = card.getAttribute('data-urn') ||
                    (card.closest('[data-urn]') || {getAttribute: () => ''}).getAttribute('data-urn');
        if (urn && urn.includes('activity')) url = 'https://www.linkedin.com/feed/update/' + urn + '/';
        const link = card.querySelector('a[href*="/feed/update/urn:li:activity"], a[href*="/posts/"]');
        if (!url && link && !box.contains(link)) url = link.href.split('?')[0];
      }
      let age = '';
      const item = card;
      if (item) {
        for (const el of item.querySelectorAll('p, span')) {
          if (box.contains(el)) break;  // the age is in the header, above the text
          const t = (el.textContent || '').trim();
          if (t.length < 25 && /^\\d+\\s?(mo|yr|m|h|d|w)\\b/.test(t)) { age = t; break; }
        }
      }
      posts.push({ author, author_url: authorUrl, headline, text, post_url: url, age });
    });
  return posts;
}
"""

# Scroll the biggest scrollable element that contains posts (or the window).
SCROLL_JS = """
(stepPx) => {
  let best = null, bestScore = -1;
  for (const el of document.querySelectorAll('main, div, section')) {
    const s = getComputedStyle(el);
    if (!['auto', 'scroll'].includes(s.overflowY) || el.scrollHeight <= el.clientHeight + 50) continue;
    const score = el.querySelectorAll('[data-testid="expandable-text-box"], article').length * 1000
      + el.scrollHeight;
    if (score > bestScore) { bestScore = score; best = el; }
  }
  if (best) best.scrollBy(0, stepPx); else window.scrollBy(0, stepPx);
}
"""


# LinkedIn's own words when it thinks the account is a bot: stop at once, don't push on.
UNUSUAL_TRAFFIC_RE = re.compile(
    r"unusual (?:search )?(?:traffic|activity)|too many requests|"
    r"reached the (?:weekly |monthly )?(?:commercial use |search )limit",
    re.IGNORECASE,
)
PAGE_TEXT_JS = "() => ((document.body && document.body.innerText) || '').slice(0, 20000)"


class UnusualTrafficError(Exception):
    """LinkedIn said it saw unusual (search) traffic from this account."""


class LoggedOutError(Exception):
    """LinkedIn sent us to a login / checkpoint page."""


class BrowserClosedError(Exception):
    """The browser window was closed while scraping."""


class ScraperSetupError(Exception):
    """Playwright or its browser is not installed."""


# ---------- progress shown by GET /scrape/status ----------


@dataclass
class ScrapeStatus:
    running: bool = False
    current_search: str | None = None
    searches_done: int = 0
    searches_total: int = 0
    posts_found: int = 0
    jobs_created: int = 0
    rejected: int = 0
    duplicates: int = 0
    error: str | None = None
    blocked: bool = False  # LinkedIn showed a login / captcha page: the scheduler pauses scraping
    unusual_traffic: bool = False  # LinkedIn warned about unusual traffic: paused for 48 hours
    started_at: datetime | None = None
    finished_at: datetime | None = None


status = ScrapeStatus()
_lock = threading.Lock()


def try_start(total: int) -> bool:
    """Mark a run as started. False if one is already running (thread-safe)."""
    global status
    with _lock:
        if status.running:
            return False
        status = ScrapeStatus(running=True, searches_total=total, started_at=datetime.now(UTC))
        return True


def get_status() -> dict[str, Any]:
    return asdict(status)


# ---------- pure helpers ----------


def build_search_url(term: str) -> str:
    """LinkedIn content search: posts from the last 24 h, newest first."""
    return (
        "https://www.linkedin.com/search/results/content/"
        f"?keywords={quote(term)}"
        "&origin=FACETED_SEARCH"
        "&sortBy=%5B%22date_posted%22%5D"
        "&datePosted=%5B%22past-24h%22%5D"
    )


def parse_age(text: str | None) -> timedelta | None:
    """'9m •' -> 9 minutes, '3h' -> 3 hours, '1mo' -> 30 days. None if it isn't an age."""
    match = AGE_RE.match((text or "").strip())
    if not match:
        return None
    return timedelta(seconds=int(match.group(1)) * AGE_UNIT_SECONDS[match.group(2)])


def posted_before(age_text: str | None, cutoff: datetime, now: datetime) -> bool:
    """True if the post's age proves it was posted before cutoff (with COVERED_MARGIN to spare)."""
    age = parse_age(age_text)
    return age is not None and now - age < cutoff - COVERED_MARGIN


def is_logged_out(url: str) -> bool:
    """True if LinkedIn sent us to a login, captcha or guest page."""
    if any(marker in url for marker in LOGGED_OUT_MARKERS):
        return True
    # A logged-out visitor can also land on the guest homepage www.linkedin.com/
    parts = urlparse(url)
    return parts.netloc.endswith("linkedin.com") and parts.path in ("", "/")


# ---------- saving ----------


def save_posts(session: Session, posts: list[dict]) -> dict[str, int]:
    """Store new posts, run the filters, create Jobs. Returns counts.

    - Same post seen before (text_hash)  -> skipped as duplicate
    - Email already has a Job            -> RawPost saved, no new Job
      (except: a REJECTED job is re-opened if this newer post passes)
    - Email was emailed by the old scripts -> Job is rejected ("emailed by old script")

    Performance (Part F): a fixed number of queries per batch, not per post.
    """
    counts = {"posts_found": 0, "jobs_created": 0, "rejected": 0, "duplicates": 0}
    new_posts = _new_posts(session, posts, counts)

    # 1. Insert all new RawPosts together (one flush = batched INSERTs, gives ids).
    raws = [
        RawPost(
            author=p.get("author") or None,
            author_url=_linkedin_url(p.get("author_url")),
            headline=p.get("headline") or None,
            text=text,
            post_url=_linkedin_url(p.get("post_url")),
            text_hash=h,
        )
        for p, text, h in new_posts
    ]
    session.add_all(raws)
    session.flush()
    counts["posts_found"] = len(raws)

    # 2. Filter every post, then load ALL existing jobs for these emails in ONE query.
    results = [
        evaluate_post(r.text, settings, extra_text=f"{r.author or ''} {r.headline or ''}") for r in raws
    ]
    emails = {r.email for r in results if r.email}
    # The filters are pure functions (no database), so this database check comes right after.
    old = old_script_emails(session, emails)
    results = [reject_old_script(r) if r.email in old else r for r in results]
    jobs_by_email = {j.email: j for j in session.exec(select(Job).where(Job.email.in_(emails))).all()}

    # 3. Create / update jobs in memory, then ONE commit (each commit waits for the disk).
    for raw, result in zip(raws, results, strict=True):
        counts[_save_job(session, raw, result, jobs_by_email)] += 1
    session.commit()
    return counts


def _linkedin_url(url: str | None) -> str | None:
    """Keep only real LinkedIn links (they are shown as clickable links in the UI)."""
    return url if url and url.startswith("https://www.linkedin.com/") else None


def reject_old_script(result: FilterResult) -> FilterResult:
    """Same result, but rejected: the old scripts already emailed this address."""
    return FilterResult(
        passed=False,
        reason=OLD_SCRIPT_REASON,
        email=result.email,
        technologies=result.technologies,
        min_years=result.min_years,
    )


def _new_posts(session: Session, posts: list[dict], counts: dict[str, int]) -> list[tuple[dict, str, str]]:
    """Return (post, text, hash) for posts not seen before, with ONE query for all hashes."""
    candidates: list[tuple[dict, str, str]] = []
    seen: set[str] = set()
    for post in posts:
        text = (post.get("text") or "").strip()
        h = text_hash(text) if text else None
        if not text or h in seen:
            counts["duplicates"] += bool(text)
            continue
        seen.add(h)
        candidates.append((post, text, h))
    known = set(session.exec(select(RawPost.text_hash).where(RawPost.text_hash.in_(seen))).all())
    counts["duplicates"] += sum(1 for _, _, h in candidates if h in known)
    return [c for c in candidates if c[2] not in known]


def _save_job(session: Session, raw: RawPost, result: FilterResult, jobs_by_email: dict[str, Job]) -> str:
    """Create or update the Job for one post. Returns which counter to bump."""
    if result.email is None:
        return "rejected"  # no email -> nothing to apply to, keep only the RawPost

    existing = jobs_by_email.get(result.email)
    if existing:
        if existing.status == JobStatus.rejected and result.passed:
            _fill_job(existing, raw, result)  # the recruiter posted a better-fitting job
            return "jobs_created"
        return "duplicates"

    job = Job(email=result.email, email_domain=result.email.split("@", 1)[1], source="linkedin")
    _fill_job(job, raw, result)
    session.add(job)
    jobs_by_email[job.email] = job  # the same email twice in one batch -> one job
    return "jobs_created" if result.passed else "rejected"


def _fill_job(job: Job, raw: RawPost, result: FilterResult) -> None:
    """Copy the post and its filter result onto the job."""
    job.raw_post_id = raw.id
    job.author_name = raw.author
    job.technology = ", ".join(result.technologies) or None
    job.min_years = result.min_years
    job.tags = scam.add_tags(tags_text(raw.text), result.tags)
    job.country = result.country
    job.gulf_tier = result.tier
    job.status = JobStatus.new if result.passed else JobStatus.rejected
    job.reject_reason = result.reason


# ---------- browser ----------

# The old extractor's BrowserManager.setup() launch arguments, minus three unsafe ones:
# --no-sandbox (turns off Chrome's security sandbox; Playwright would add it by default,
#   so chromium_sandbox=True below keeps the sandbox ON),
# --disable-blink-features=AutomationControlled (hides automation from the website) and
# --disable-features=IsolateOrigins,site-per-process (turns off site isolation, which keeps
# one website from reading another website's data in memory).
OLD_LAUNCH_ARGS = [
    "--no-first-run",
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
]
OLD_VIEWPORT = {"width": 1366, "height": 768}
CHROMIUM_VIEWPORT = {"width": 1366, "height": 850}
# Where Playwright looks for Google Chrome (channel="chrome") on Linux.
CHROME_PATHS = ("/opt/google/chrome/chrome",)
NO_CHROME_MSG = (
    "Google Chrome is not installed (needed for BROWSER_MODE=chrome_profile). "
    "Install Chrome, or set BROWSER_MODE=chromium in backend/.env."
)


def chrome_installed() -> bool:
    """True if Google Chrome is installed where Playwright looks for it."""
    return any(Path(p).exists() for p in CHROME_PATHS) or bool(shutil.which("google-chrome"))


def open_browser(playwright: "Playwright") -> "BrowserContext":
    """Open the browser on a persistent profile (cookies are kept, so you stay logged in).

    chrome_profile: installed Google Chrome, launched with the old project's exact
                    arguments, on a COPY of its profile (data/chrome_profile).
    chromium:       Playwright's own Chromium on data/browser_profile.
    """
    profile = str(settings.browser_profile_dir)
    if settings.BROWSER_MODE == "chrome_profile":
        if not chrome_installed():
            raise ScraperSetupError(NO_CHROME_MSG)
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=profile,
            channel="chrome",
            headless=False,
            chromium_sandbox=True,  # never --no-sandbox
            args=OLD_LAUNCH_ARGS,
            viewport=OLD_VIEWPORT,
        )
    else:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=profile,
            headless=False,
            chromium_sandbox=True,  # never --no-sandbox
            viewport=CHROMIUM_VIEWPORT,
        )
    context.set_default_timeout(PAGE_TIMEOUT_MS)
    return context


def _start_playwright() -> "PlaywrightContextManager":
    from playwright.sync_api import sync_playwright

    return sync_playwright()


def _now() -> float:
    return time.monotonic()  # a function, so tests can replace it


@dataclass
class SearchResult:
    posts: list[dict]
    # Why scrolling ended: "covered" (reached posts an earlier run already read), "idle"
    # (nothing new for IDLE_SECONDS) or "time" (MAX_MINUTES_PER_SEARCH).
    stopped: str


def _unusual_traffic_check(page: "Page") -> None:
    """Raise UnusualTrafficError if the page shows LinkedIn's "unusual traffic" warning."""
    try:
        text = _run_js(page, PAGE_TEXT_JS)
    except PlaywrightError:
        return  # can't read the page: the normal timeout handling takes over
    if isinstance(text, str) and (found := UNUSUAL_TRAFFIC_RE.search(text)):
        raise UnusualTrafficError(f"LinkedIn says: '{found.group(0)}'")


def _logged_out_check(page: "Page") -> None:
    if is_logged_out(page.url):
        raise LoggedOutError(f"LinkedIn logged us out (at {page.url}). Run: python -m app.scraper --login")


def _run_js(page: "Page", js: str, arg: object = None, timeout_ms: float = JS_TIMEOUT_MS) -> Any:
    """Run a function in the page, like page.evaluate, but give up after timeout_ms.

    page.evaluate waits forever if the page freezes. wait_for_function has a timeout, and it
    returns as soon as the function gives something truthy, so the result is wrapped in an
    object (0 or "" would make it wait). The function runs once.
    """
    wrapped = f"(arg) => ({{ value: ({js.strip()})(arg) }})"
    return page.wait_for_function(wrapped, arg=arg, timeout=timeout_ms).json_value()["value"]


def scrape_search(
    page: "Page",
    term: str,
    max_seconds: float,
    idle_seconds: float = IDLE_SECONDS,
    sleep: Sleep = time.sleep,
    clock: Callable[[], float] | None = None,
    is_covered: CoverageCheck | None = None,
) -> SearchResult:
    """Scroll one search and collect posts until time is up, nothing new for idle_seconds, or
    STOP_AFTER_COVERED posts in a row were already covered by an earlier run (is_covered).

    PlaywrightTimeoutError if no post appears within PAGE_TIMEOUT_MS, a call into the page hangs,
    or the whole search would take longer than MAX_SEARCH_SECONDS (a frozen page).
    """
    clock = clock or _now
    deadline = clock() + MAX_SEARCH_SECONDS

    def js(code: str, arg: object = None) -> Any:
        left_ms = (deadline - clock()) * 1000
        if left_ms <= 0:
            raise PlaywrightTimeoutError(f"search took longer than {MAX_SEARCH_SECONDS // 60} minutes")
        return _run_js(page, code, arg, timeout_ms=min(JS_TIMEOUT_MS, left_ms))

    page.goto(build_search_url(term), wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
    try:
        page.wait_for_selector(POSTS_SELECTOR, timeout=PAGE_TIMEOUT_MS)  # no fixed pause
    except PlaywrightTimeoutError:
        _logged_out_check(page)  # a login page has no posts: report that, not a timeout
        _unusual_traffic_check(page)
        raise
    _unusual_traffic_check(page)  # the warning can also show as a banner above some posts
    found: dict[str, dict] = {}
    covered_in_a_row = 0
    start = last_new = clock()
    while True:
        if clock() - start >= max_seconds:
            return SearchResult(list(found.values()), "time")
        if clock() - last_new >= idle_seconds:
            return SearchResult(list(found.values()), "idle")
        _logged_out_check(page)
        js(EXPAND_JS)
        fresh = []
        for post in js(EXTRACT_JS) or []:
            key = text_hash(post.get("text", ""))
            if key not in found:
                found[key] = post
                fresh.append(post)
                last_new = clock()
        if is_covered and fresh:
            for covered in is_covered(fresh):  # page order: newest first
                covered_in_a_row = covered_in_a_row + 1 if covered else 0
            if covered_in_a_row >= STOP_AFTER_COVERED:
                return SearchResult(list(found.values()), "covered")
        js(SCROLL_JS, SCROLL_PIXELS)
        sleep(random.uniform(*SCROLL_PAUSE_SECONDS))


def coverage_check(term: str) -> CoverageCheck | None:
    """How to tell that a post was already covered by the last successful run of this search.

    Results are newest first, so once posts are older than that run, the rest of the list was
    read then (or lay deeper than a run of the same length reaches, as before this check).
    A post counts as covered if it was saved before that run started, or its age says it was
    posted before then. None (never stop early) if this search never ran successfully.
    """
    with db.new_session() as session:
        state = session.get(AppState, LAST_OK_KEY + term)
    if state is None or not state.value:
        return None
    cutoff = datetime.fromisoformat(state.value)

    def is_covered(posts: list[dict]) -> list[bool]:
        hashes = [text_hash(p.get("text", "")) for p in posts]
        with db.new_session() as session:
            saved_before = set(
                session.exec(
                    select(RawPost.text_hash).where(
                        RawPost.text_hash.in_(hashes),
                        RawPost.scraped_at < cutoff,
                    )
                ).all()
            )
        now = datetime.now(UTC)
        return [
            h in saved_before or posted_before(p.get("age"), cutoff, now)
            for p, h in zip(posts, hashes, strict=True)
        ]

    return is_covered


def _new_page(context: "BrowserContext") -> "Page":
    try:
        return context.new_page()
    except PlaywrightError as exc:
        raise BrowserClosedError(
            "The browser window was closed, so the other searches were skipped."
        ) from exc


def _usable_page(context: "BrowserContext", page: "Page") -> "Page":
    """The same page, or a new one if the tab was closed. BrowserClosedError if the browser is gone."""
    return _new_page(context) if page.is_closed() else page


def _fresh_page(context: "BrowserContext", page: "Page") -> "Page":
    """After a timeout the tab may be frozen: open a new one and close the old one."""
    new = _new_page(context)
    try:
        page.close()
    except PlaywrightError as exc:  # already closed or crashed
        log.debug("Closing the old tab failed: %s", type(exc).__name__)
    return new


def _throttled(timeouts: int) -> str:
    """Stop message + notification when LinkedIn keeps timing out."""
    text = (
        f"{timeouts} searches timed out in this run, so LinkedIn is probably throttling. "
        "Scraping stopped for this run; the next scheduled run tries again."
    )
    notify.notify("LinkedIn scraping stopped", text)
    return text


def run_scrape(searches: list[str], max_minutes: float | None = None, sleep: Sleep = time.sleep) -> None:
    """Background task: run every search, save posts after each one."""
    max_seconds = (max_minutes or settings.MAX_MINUTES_PER_SEARCH) * 60
    timeouts = 0
    try:
        display.ensure_display()  # a service has no DISPLAY: find the screen before opening Chrome
        with _start_playwright() as pw:
            context = open_browser(pw)
            try:
                page = context.pages[0] if context.pages else context.new_page()
                _check_login(page)
                for i, term in enumerate(searches):
                    try:
                        _run_one_search(page, term, max_seconds, sleep)
                    except (LoggedOutError, UnusualTrafficError):
                        raise  # no point trying the other searches
                    except PlaywrightTimeoutError as exc:  # slow, throttled or frozen page
                        timeouts += 1
                        log.warning(
                            "Search %r timed out (%d of %d allowed): %s",
                            term,
                            timeouts,
                            MAX_TIMEOUTS_PER_RUN,
                            _friendly_error(exc),
                        )
                        status.error = f"search '{term}' timed out: {_friendly_error(exc)}"
                        if timeouts >= MAX_TIMEOUTS_PER_RUN:
                            status.error = _throttled(timeouts)
                            log.warning("Scrape stopped: %s", status.error)
                            break
                        page = _fresh_page(context, page)
                    except (PlaywrightError, SQLAlchemyError) as exc:  # e.g. the tab crashed: next search
                        log.warning("Search %r failed: %s", term, _friendly_error(exc))
                        status.error = f"search '{term}' failed: {_friendly_error(exc)}"
                        page = _usable_page(context, page)
                    if i < len(searches) - 1:
                        sleep(random.uniform(*SEARCH_PAUSE_SECONDS))
            finally:
                context.close()
    except LoggedOutError as exc:
        log.warning("Scrape stopped: %s", exc)
        status.blocked = True
        status.error = str(exc)
    except UnusualTrafficError as exc:
        log.warning("Scrape stopped: %s", exc)
        status.unusual_traffic = True
        status.error = f"LinkedIn detected unusual traffic ({exc}). Scraping stopped."
    except BrowserClosedError as exc:
        log.warning("Scrape stopped: %s", exc)
        status.error = str(exc)
    except display.NoDisplayError as exc:
        log.warning("Scrape stopped: %s", exc)
        status.error = str(exc)
        notify.notify("LinkedIn scraping can't start", str(exc))
    except Exception as exc:  # background task: anything unexpected is logged and shown in /scrape/status
        log.exception("Scrape failed")
        status.error = _friendly_error(exc)
    finally:
        status.running = False
        status.current_search = None
        status.finished_at = datetime.now(UTC)


def _check_login(page: "Page") -> None:
    page.goto(LINKEDIN_FEED, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
    if is_logged_out(page.url):
        raise LoggedOutError("Not logged in to LinkedIn. Run once: python -m app.scraper --login")


def _run_one_search(page: "Page", term: str, max_seconds: float, sleep: Sleep) -> None:
    """Scrape one search term, save its posts and add the counts to the status."""
    status.current_search = term
    started = datetime.now(UTC)
    result = scrape_search(page, term, max_seconds, sleep=sleep, is_covered=coverage_check(term))
    with db.new_session() as session:
        counts = save_posts(session, result.posts)
        # This search read the list from the top: the next run may stop where this one started.
        session.merge(AppState(key=LAST_OK_KEY + term, value=started.isoformat()))
        session.commit()
    for key, value in counts.items():
        setattr(status, key, getattr(status, key) + value)
    status.searches_done += 1
    log.info("Search %r: %s, stopped: %s", term, counts, result.stopped)


def _friendly_error(exc: Exception) -> str:
    """Turn a Playwright error into a one-line fix the user can act on."""
    text = str(exc)
    if "distribution 'chrome' is not found" in text:
        return NO_CHROME_MSG
    if "Executable doesn't exist" in text or "playwright install" in text:
        return "Chromium is not installed. Run: .venv/bin/playwright install chromium"
    if "without having a XServer running" in text or "Missing X server" in text:
        return display.NO_SCREEN_MSG
    if "ProcessSingleton" in text or "already in use" in text:
        return "The browser profile is in use. Close the other scraper/--login browser window first."
    return f"{type(exc).__name__}: {text}"[:MAX_ERROR_CHARS]


# ---------- one-time manual login ----------


def login() -> None:
    """Open a browser window so you can log in to LinkedIn by hand, once."""
    display.ensure_display()
    with _start_playwright() as pw:
        context = open_browser(pw)
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(LINKEDIN_LOGIN)
        input("Log in to LinkedIn in the browser window, then press ENTER here... ")
        page.goto(LINKEDIN_FEED, wait_until="domcontentloaded")
        log.info("Logged in." if not is_logged_out(page.url) else "Still logged out: try again.")
        context.close()


def check_login(sleep: Sleep = time.sleep) -> bool:
    """Open the LinkedIn feed with the chosen profile, report, close. Scrapes nothing."""
    log.info("BROWSER_MODE=%s  profile=%s", settings.BROWSER_MODE, settings.browser_profile_dir)
    with _start_playwright() as pw:
        context = open_browser(pw)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(LINKEDIN_FEED, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
            sleep(PAGE_SETTLE_SECONDS)
            logged_in = not is_logged_out(page.url)
        finally:
            context.close()
    if logged_in:
        log.info("Logged in")
    else:
        log.info("Not logged in (LinkedIn sent us to %s)", page.url)
    return logged_in


def main() -> None:
    """Command line: --login or --check-login."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    parser = argparse.ArgumentParser(description="LinkedIn scraper")
    parser.add_argument("--login", action="store_true", help="open a browser to log in once")
    parser.add_argument(
        "--check-login",
        action="store_true",
        help="open LinkedIn, print 'Logged in' or 'Not logged in', close",
    )
    args = parser.parse_args()
    try:
        if args.login:
            login()
        elif args.check_login:
            raise SystemExit(0 if check_login() else 1)
        else:
            parser.print_help()
    except ScraperSetupError as exc:
        raise SystemExit(f"Error: {exc}") from None
    except PlaywrightError as exc:
        raise SystemExit(f"Error: {_friendly_error(exc)}") from None


if __name__ == "__main__":
    main()
