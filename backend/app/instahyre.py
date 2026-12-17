"""Instahyre "Interested" clicker: optional, OFF by default, DRY-RUN by default.

For Instahyre jobs already in the database (from Instahyre alert emails) that passed every
filter and the scam detector and have a match score of at least 70, it opens the job page in a
SEPARATE Chrome profile (data/instahyre_profile, where you logged in yourself with --login)
and clicks the one "Interested" (or "Apply") button. Then it checks that the page says it
worked, and marks the job "applied (Instahyre)".

Gentle limits: at most 10 clicks a day, a random 2-5 minute gap between jobs, only between
10:00 and 20:00 local time, at most one run a day at a random time.

Stop rules: a CAPTCHA, a login page, an "unusual activity" message or ANY page it does not
recognise stops the run at once and pauses the clicker for 7 days, with a Telegram warning
and a screenshot. It never solves CAPTCHAs, never hides that it is automated, never types
anything (no messages, no forms), never accepts invites and never changes your profile or
settings: the only thing it ever clicks is one button whose whole text is "Interested",
"I'm interested", "Apply" or "Apply now", on an instahyre.com/job-... page.

Log in once:       python -m app.instahyre --login
A dry run now:     python -m app.instahyre --dry-run-now   (only logs what it WOULD click)
"""

import argparse
import json
import logging
import random
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from datetime import time as clock_time
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

from sqlmodel import Session, select

from app import db, display, notify, scam
from app.config import DATA_DIR, settings
from app.models import AppState, Job, JobStatus

log = logging.getLogger(__name__)

# ---------- limits (fixed on purpose: not settings that could be raised by mistake) ----------

MAX_CLICKS_PER_DAY = 10
GAP_SECONDS = (120, 300)  # a random 2-5 minute gap between two jobs
START_HOUR, END_HOUR = 10, 20  # local time: nothing is opened outside 10:00-20:00
# the planned run starts by 19:00, so 10 jobs with 2-5 minute gaps still end before 20:00
LATEST_START_HOUR = 19
MIN_SCORE = 70
PAUSE_DAYS = 7
SETTLE_SECONDS = 4  # let the page finish loading / react to the click before reading it
LOG_KEPT = 30

SOURCE = "alert:instahyre"
APPLIED_VIA = "instahyre"
LOGIN_URL = "https://www.instahyre.com/login/"
JOB_URL_RE = re.compile(r"^https://(?:www\.)?instahyre\.com/job-\d+[\w-]*/?(?:[?#]\S*)?$", re.IGNORECASE)
SCREENSHOT_DIR = DATA_DIR / "instahyre_screenshots"

# AppState keys
ON = "instahyre_on"  # "true" / anything else = OFF (the default)
DRY_RUN = "instahyre_dry_run"  # "false" = really click; anything else = dry run (the default)
PAUSED = "instahyre_paused"  # why it stopped
PAUSED_UNTIL = "instahyre_paused_until"  # ISO time, UTC
CLICKS = "instahyre_clicks"  # "2026-12-14:3" real clicks today
WOULD_CLICK = "instahyre_would_click"  # "2026-12-14:3" dry-run "would click" today
LAST_RUN = "instahyre_last_run"  # "2026-12-14" (real runs)
LAST_DRY_RUN = "instahyre_last_dry_run"  # "2026-12-14" (dry runs)
LOG = "instahyre_log"  # JSON list of the last LOG_KEPT actions, newest last

RUN_JOB_ID = "instahyre-run"
PLAN_JOB_ID = "instahyre-plan"

_run_lock = threading.Lock()


# ---------- reading a page ----------


@dataclass
class PageView:
    """What the clicker sees on a page: its address, visible text and visible buttons."""

    url: str
    text: str = ""
    buttons: list[str] = field(default_factory=list)  # visible button / link texts
    has_password: bool = False  # a password box = a login form
    frames: list[str] = field(default_factory=list)  # iframe addresses (CAPTCHA widgets live there)


VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}
)
SKIP_TAGS = frozenset({"script", "style", "noscript", "template", "head"})
CLICKABLE_TAGS = frozenset({"button", "a"})
HIDDEN_CLASS_RE = re.compile(r"\b(?:ng-hide|hidden|d-none|sr-only|invisible)\b")
HIDDEN_STYLE_RE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden")


def _hidden(attrs: dict[str, str | None]) -> bool:
    return (
        "hidden" in attrs
        or attrs.get("aria-hidden") == "true"
        or bool(HIDDEN_CLASS_RE.search(attrs.get("class") or ""))
        or bool(HIDDEN_STYLE_RE.search(attrs.get("style") or ""))
    )


class _ViewParser(HTMLParser):
    """HTML -> PageView. Hidden elements (and everything inside them) are left out."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, bool]] = []  # (tag, hides its content)
        self.text: list[str] = []
        self.buttons: list[str] = []
        self.has_password = False
        self.frames: list[str] = []
        self._button: list[str] | None = None
        self._button_depth = 0

    def _invisible(self) -> bool:
        return any(hides for _, hides in self.stack)

    def handle_starttag(self, tag: str, attr_list: list[tuple[str, str | None]]) -> None:
        attrs = dict(attr_list)
        hides = tag in SKIP_TAGS or _hidden(attrs)
        if tag == "iframe" and attrs.get("src"):
            self.frames.append(attrs["src"] or "")  # a hidden CAPTCHA frame still counts
        if tag == "input" and not hides and not self._invisible():
            kind = (attrs.get("type") or "").lower()
            if kind == "password":
                self.has_password = True
            elif kind in ("submit", "button") and attrs.get("value"):
                self.buttons.append(" ".join((attrs["value"] or "").split()))
        if tag in VOID_TAGS:
            return
        self.stack.append((tag, hides))
        clickable = tag in CLICKABLE_TAGS or attrs.get("role") == "button"
        if clickable and self._button is None and not self._invisible():
            self._button, self._button_depth = [], len(self.stack)

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID_TAGS or not any(t == tag for t, _ in self.stack):
            return
        while self.stack:
            if self._button is not None and len(self.stack) == self._button_depth:
                label = " ".join("".join(self._button).split())
                if label:
                    self.buttons.append(label)
                self._button = None
            if self.stack.pop()[0] == tag:
                break

    def handle_data(self, data: str) -> None:
        if self._invisible():
            return
        self.text.append(data)
        if self._button is not None:
            self._button.append(data)


def view_from_html(url: str, html: str) -> PageView:
    parser = _ViewParser()
    parser.feed(html)
    parser.close()
    text = " ".join(" ".join(parser.text).split())
    return PageView(url, text, parser.buttons, parser.has_password, parser.frames)


# ---------- what the page is ----------

CLICK_LABELS = ("interested", "i'm interested", "i am interested", "apply", "apply now")
DONE_BUTTON_RE = re.compile(
    r"^(?:applied|already applied|interested\s*✓|✓\s*interested|interest (?:shown|sent|expressed)|"
    r"application sent|shortlisted)$",
    re.IGNORECASE,
)
DONE_TEXT_RE = re.compile(
    r"\b(?:you(?:'ve| have) (?:already )?(?:applied|shown interest|expressed interest)|"
    r"already applied|application (?:sent|submitted)(?: successfully)?|"
    r"(?:we|recruiter) (?:will|have) (?:let|notified) the (?:recruiter|employer))",
    re.IGNORECASE,
)
CLOSED_RE = re.compile(
    r"\b(?:no longer (?:accepting applications|available|active)|job (?:has been |is )?closed|"
    r"this job (?:has )?expired|position (?:has been )?filled)\b",
    re.IGNORECASE,
)
CAPTCHA_RE = re.compile(
    r"captcha|verify (?:that )?you(?:'re| are) (?:a )?human|i'?m not a robot|are you a robot|"
    r"checking (?:if the site connection is secure|your browser)|security check",
    re.IGNORECASE,
)
CAPTCHA_FRAME_RE = re.compile(
    r"recaptcha|hcaptcha|challenges\.cloudflare|turnstile|arkoselabs|funcaptcha", re.IGNORECASE
)
UNUSUAL_RE = re.compile(
    r"unusual activity|suspicious activity|too many requests|temporarily (?:blocked|restricted|suspended)|"
    r"rate limit|access denied|account (?:has been )?(?:suspended|restricted|blocked)",
    re.IGNORECASE,
)
LOGIN_PATH_RE = re.compile(r"^/(?:login|signup|sign-up|accounts?/login|candidate/login)", re.IGNORECASE)

STOP_KINDS = frozenset({"captcha", "login", "unusual", "unexpected"})


@dataclass(frozen=True)
class Verdict:
    kind: str  # ready / done / closed, or a stop kind: captcha / login / unusual / unexpected
    detail: str = ""  # ready: the button label to click; a stop: why


def classify(view: PageView) -> Verdict:
    """What this page is. Anything not clearly an Instahyre job page is "unexpected"."""
    parts = urlsplit(view.url)
    host = parts.hostname or ""
    if any(CAPTCHA_FRAME_RE.search(f) for f in view.frames) or CAPTCHA_RE.search(view.text):
        return Verdict("captcha", "a CAPTCHA / human check")
    if UNUSUAL_RE.search(view.text):
        return Verdict("unusual", f"an unusual-activity message: {UNUSUAL_RE.search(view.text).group(0)!r}")
    if host != "instahyre.com" and not host.endswith(".instahyre.com"):
        return Verdict("unexpected", f"the browser left Instahyre ({host or view.url})")
    if LOGIN_PATH_RE.match(parts.path) or view.has_password:
        return Verdict("login", "the login page (you are logged out)")
    labels = [b for b in view.buttons if b.lower() in CLICK_LABELS]
    if any(DONE_BUTTON_RE.match(b) for b in view.buttons) or DONE_TEXT_RE.search(view.text):
        return Verdict("done", "already applied / interest shown")
    if CLOSED_RE.search(view.text):
        return Verdict("closed", CLOSED_RE.search(view.text).group(0))
    if not JOB_URL_RE.match(view.url):
        return Verdict("unexpected", f"not a job page: {parts.path}")
    if len(labels) == 1:
        return Verdict("ready", labels[0])
    if len(labels) > 1:
        return Verdict("unexpected", f"more than one button to click: {', '.join(labels)}")
    return Verdict("unexpected", "no Interested or Apply button")


# ---------- the browser ----------


class Browser(Protocol):
    def open(self, url: str) -> PageView: ...
    def click(self, label: str) -> PageView: ...
    def screenshot(self, path: Path) -> None: ...
    def close(self) -> None: ...


class ClickRefusedError(Exception):
    """The button to click is not there exactly once: nothing was clicked."""


CLICKABLE_SELECTOR = "button, a, [role=button], input[type=submit], input[type=button]"


class PlaywrightBrowser:
    """Google Chrome (or Playwright's Chromium) on the separate Instahyre profile, in a normal
    visible window. No tricks: no stealth arguments, no fake user agent, the sandbox stays on."""

    def __init__(self, headless: bool = False) -> None:
        from playwright.sync_api import sync_playwright

        from app.scraper import chrome_installed

        display.ensure_display()  # a service has no DISPLAY: find the screen first
        self._pw = sync_playwright().start()
        profile = settings.instahyre_profile_dir
        profile.mkdir(parents=True, exist_ok=True)
        self.context = self._pw.chromium.launch_persistent_context(
            user_data_dir=str(profile),
            channel="chrome" if chrome_installed() else None,
            headless=headless,
            chromium_sandbox=True,
        )
        self.context.set_default_timeout(30_000)
        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()

    def _view(self) -> PageView:
        time.sleep(SETTLE_SECONDS)
        view = view_from_html(self.page.url, self.page.content())
        view.frames = [f.url for f in self.page.frames if f.url] + view.frames
        return view

    def open(self, url: str) -> PageView:
        self.page.goto(url, wait_until="domcontentloaded")
        return self._view()

    def click(self, label: str) -> PageView:
        exact = re.compile(rf"^\s*{re.escape(label)}\s*$", re.IGNORECASE)
        target = self.page.locator(CLICKABLE_SELECTOR).filter(has_text=exact).filter(visible=True)
        if target.count() != 1:
            raise ClickRefusedError(f"{target.count()} visible {label!r} buttons, expected exactly 1")
        target.click()
        return self._view()

    def screenshot(self, path: Path) -> None:
        self.page.screenshot(path=str(path), full_page=False)

    def close(self) -> None:
        try:
            self.context.close()
        finally:
            self._pw.stop()


# ---------- saved state ----------


def _state(session: Session, key: str) -> str | None:
    row = session.get(AppState, key)
    return row.value if row else None


def _set(session: Session, key: str, value: str | None) -> None:
    row = session.get(AppState, key) or AppState(key=key)
    row.value = value
    session.add(row)
    session.commit()


def _local_now() -> datetime:
    return datetime.now().astimezone()


def _count_today(session: Session, key: str, today: date) -> int:
    day, _, count = (_state(session, key) or "").partition(":")
    return int(count) if day == today.isoformat() and count.isdigit() else 0


def _add_one(session: Session, key: str, today: date) -> None:
    _set(session, key, f"{today.isoformat()}:{_count_today(session, key, today) + 1}")


def _log(session: Session, entry: dict[str, Any]) -> None:
    entries = json.loads(_state(session, LOG) or "[]")
    entries.append({"at": datetime.now(UTC).isoformat(), **entry})
    _set(session, LOG, json.dumps(entries[-LOG_KEPT:]))


def is_on(session: Session) -> bool:
    return _state(session, ON) == "true"


def is_dry_run(session: Session) -> bool:
    return _state(session, DRY_RUN) != "false"


def set_on(on: bool) -> None:
    with db.new_session() as session:
        _set(session, ON, "true" if on else "false")
    log.info("Instahyre clicker switched %s", "ON" if on else "OFF")


def set_dry_run(on: bool) -> None:
    with db.new_session() as session:
        _set(session, DRY_RUN, "true" if on else "false")
    log.info("Instahyre clicker dry run %s", "ON" if on else "OFF")


def resume() -> None:
    """Clear the 7-day pause by hand (after you checked Instahyre in your own browser)."""
    with db.new_session() as session:
        _set(session, PAUSED, None)
        _set(session, PAUSED_UNTIL, None)


def pause_reason(session: Session) -> str | None:
    until = _state(session, PAUSED_UNTIL)
    if not until:
        return None
    end = datetime.fromisoformat(until)
    if end <= datetime.now(UTC):
        _set(session, PAUSED, None)
        _set(session, PAUSED_UNTIL, None)
        return None
    return f"paused until {end.astimezone().strftime('%a %d %b %H:%M')}: {_state(session, PAUSED)}"


def block_reason(session: Session, dry: bool, now: datetime, scheduled: bool) -> str | None:
    """Why a run must NOT start now, or None."""
    if scheduled and not is_on(session):
        return "the Instahyre clicker is switched OFF"
    if not dry and not is_on(session):
        return "the Instahyre clicker is switched OFF (only a dry run is allowed)"
    if reason := pause_reason(session):
        return reason
    if not START_HOUR <= now.hour < END_HOUR:
        return f"only between {START_HOUR}:00 and {END_HOUR}:00"
    if _state(session, LAST_DRY_RUN if dry else LAST_RUN) == now.date().isoformat():
        return f"a {'dry' if dry else 'real'} run already happened today (max 1 a day)"
    if not dry and _count_today(session, CLICKS, now.date()) >= MAX_CLICKS_PER_DAY:
        return f"{MAX_CLICKS_PER_DAY} clicks already today"
    return None


# ---------- which jobs ----------


def eligible_jobs(session: Session, limit: int = MAX_CLICKS_PER_DAY) -> list[Job]:
    """Instahyre jobs from the alert emails that passed every filter (they wait in "Apply
    manually"), score >= 70, an instahyre.com/job-... link, no scam signs, best match first."""
    rows = session.exec(
        select(Job)
        .where(Job.source == SOURCE, Job.status == JobStatus.apply_manually, Job.match_score >= MIN_SCORE)
        .order_by(Job.match_score.desc(), Job.id.desc())
    ).all()
    good = []
    for job in rows:
        text = " ".join(filter(None, [job.role, job.company, job.location, job.tags]))
        if not JOB_URL_RE.match(job.apply_url or "") or scam.reject_reason(text):
            continue
        if job.tags and scam.CHECK in job.tags:  # "check carefully: ..." -> you decide, not the clicker
            continue
        good.append(job)
    return good[:limit]


# ---------- one run ----------


def _stop(session: Session, browser: Browser | None, verdict: Verdict, url: str) -> dict[str, Any]:
    """Stop at once, pause for 7 days, warn with a screenshot."""
    shot = None
    if browser is not None:
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        path = SCREENSHOT_DIR / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{verdict.kind}.png"
        try:
            browser.screenshot(path)
            shot = str(path)
        except Exception:  # a failed screenshot must not hide the warning
            log.exception("Instahyre screenshot failed")
    until = datetime.now(UTC) + timedelta(days=PAUSE_DAYS)
    _set(session, PAUSED, f"{verdict.kind}: {verdict.detail}")
    _set(session, PAUSED_UNTIL, until.isoformat())
    _log(session, {"action": "stopped", "kind": verdict.kind, "detail": verdict.detail, "url": url,
                   "screenshot": shot})  # fmt: skip
    notify.notify(
        "Instahyre clicker stopped and paused for 7 days",
        f"It saw {verdict.detail} on {url}. Screenshot: {shot or 'not available'}. Nothing more is "
        f"clicked until {until.astimezone().strftime('%a %d %b %H:%M')}. Open Instahyre in your own "
        "browser to check your account; you can resume early from the Dashboard.",
    )
    return {"stopped": verdict.kind, "detail": verdict.detail, "url": url, "screenshot": shot}


def _mark_applied(session: Session, job: Job, how: str) -> None:
    job.status = JobStatus.applied
    job.applied_via = APPLIED_VIA
    job.applied_at = datetime.now(UTC)
    job.reject_reason = None
    session.add(job)
    session.commit()
    _log(session, {"action": how, "job_id": job.id, "role": job.role, "company": job.company,
                   "url": job.apply_url})  # fmt: skip


def _handle_job(
    session: Session, browser: Browser, job: Job, dry: bool, today: date
) -> dict[str, Any] | None:
    """One job. Returns the stop result if the run must stop, else None."""
    url = job.apply_url or ""
    verdict = classify(browser.open(url))
    if verdict.kind in STOP_KINDS:
        return _stop(session, browser, verdict, url)
    if verdict.kind == "closed":
        job.status, job.reject_reason = JobStatus.skipped, f"instahyre: {verdict.detail}"
        session.add(job)
        session.commit()
        _log(session, {"action": "closed", "job_id": job.id, "role": job.role, "url": url})
    elif verdict.kind == "done":
        _mark_applied(session, job, "already applied")
    elif dry:
        _add_one(session, WOULD_CLICK, today)
        _log(session, {"action": f"would click {verdict.detail!r}", "job_id": job.id, "role": job.role,
                       "company": job.company, "url": url})  # fmt: skip
    else:
        _add_one(session, CLICKS, today)  # counted as soon as it is clicked
        try:
            after = classify(browser.click(verdict.detail))
        except ClickRefusedError as exc:
            return _stop(session, browser, Verdict("unexpected", str(exc)), url)
        if after.kind != "done":
            not_confirmed = Verdict("unexpected", "the page did not confirm the click")
            why = after if after.kind in STOP_KINDS else not_confirmed
            return _stop(session, browser, why, url)
        _mark_applied(session, job, f"clicked {verdict.detail!r}")
    return None


def run(
    trigger: str,
    *,
    dry: bool | None = None,
    open_browser: Callable[[], Browser] = PlaywrightBrowser,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], datetime] = _local_now,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """One run: trigger "schedule" (needs the switch ON) or "manual". dry=None: the Dashboard's
    DRY-RUN setting decides. Returns what happened (also kept in the log)."""
    rng = rng or random.Random()
    if not _run_lock.acquire(blocking=False):
        return {"skipped": "a run is already going"}
    browser: Browser | None = None
    try:
        with db.new_session() as session:
            dry = is_dry_run(session) if dry is None else dry
            start = now()
            if why := block_reason(session, dry, start, scheduled=trigger == "schedule"):
                log.info("Instahyre run skipped: %s", why)
                return {"skipped": why}
            _set(session, LAST_DRY_RUN if dry else LAST_RUN, start.date().isoformat())
            left = MAX_CLICKS_PER_DAY - (0 if dry else _count_today(session, CLICKS, start.date()))
            jobs = eligible_jobs(session, left)
            started = f"{'dry ' if dry else ''}run started"
            _log(session, {"action": started, "jobs": len(jobs), "trigger": trigger})
            if not jobs:
                return {"dry_run": dry, "jobs": 0}
            browser = open_browser()
            for i, job in enumerate(jobs):
                if not START_HOUR <= now().hour < END_HOUR:
                    _log(session, {"action": f"stopped at {END_HOUR}:00"})
                    break
                if stopped := _handle_job(session, browser, job, dry, start.date()):
                    return {"dry_run": dry, **stopped}
                if i < len(jobs) - 1:
                    sleep(rng.uniform(*GAP_SECONDS))
            return {
                "dry_run": dry,
                "jobs": len(jobs),
                "clicks_today": _count_today(session, CLICKS, start.date()),
                "would_click_today": _count_today(session, WOULD_CLICK, start.date()),
            }
    except Exception as exc:  # a crash (browser closed, network down): stop, no pause, tell me
        log.exception("Instahyre run failed")
        detail = f"{type(exc).__name__}: {str(exc)[:300]}"
        if isinstance(exc, display.NoDisplayError):
            detail = str(exc)  # already plain English
        notify.notify("Instahyre clicker run failed", detail)
        with db.new_session() as session:
            _log(session, {"action": "error", "detail": detail})
        return {"error": detail}
    finally:
        if browser is not None:
            browser.close()
        _run_lock.release()


def is_running() -> bool:
    return _run_lock.locked()


def start_dry_run_now() -> str | None:
    """The Dashboard's "Dry run now": checks the rules first, then runs in the background.
    Returns why not, or None if it started."""
    with db.new_session() as session:
        if why := block_reason(session, True, _local_now(), scheduled=False):
            return why
    if is_running():
        return "a run is already going"
    threading.Thread(target=run, args=("manual",), kwargs={"dry": True}, daemon=True).start()
    return None


# ---------- the daily plan ----------


def pick_run_time(day: date, rng: random.Random | None = None) -> datetime:
    """A random time between 10:00 and 19:00 local time."""
    rng = rng or random.Random()
    start = datetime.combine(day, clock_time(START_HOUR)).astimezone()
    return start + timedelta(seconds=round(rng.uniform(0, (LATEST_START_HOUR - START_HOUR) * 3600)))


def scheduled_run() -> None:
    try:
        run("schedule")
    except Exception:  # the scheduler thread must survive
        log.exception("Scheduled Instahyre run crashed")


def plan_day(scheduler: Any, rng: random.Random | None = None) -> datetime | None:
    """Plan today's one run at a random time (if that time is still ahead). Runs when the
    backend starts and every night. The run itself checks the switch, so turning it ON later
    in the day still uses today's time."""
    if scheduler is None:
        return None
    from apscheduler.triggers.date import DateTrigger

    if scheduler.get_job(RUN_JOB_ID):
        scheduler.remove_job(RUN_JOB_ID)
    when = pick_run_time(_local_now().date(), rng)
    if when <= _local_now():
        log.info("Instahyre: today's random run time has passed; next plan at midnight")
        return None
    scheduler.add_job(scheduled_run, DateTrigger(run_date=when), id=RUN_JOB_ID)
    log.info("Instahyre run planned today at %s (runs only if switched ON)", when.strftime("%H:%M"))
    return when


def next_run_at(scheduler: Any) -> datetime | None:
    job = scheduler.get_job(RUN_JOB_ID) if scheduler else None
    return job.next_run_time if job else None


def get_status(session: Session, scheduler: Any = None) -> dict[str, Any]:
    """Everything the Dashboard's Instahyre card shows."""
    today = _local_now().date()
    return {
        "enabled": is_on(session),
        "dry_run": is_dry_run(session),
        "running": is_running(),
        "clicks_today": _count_today(session, CLICKS, today),
        "would_click_today": _count_today(session, WOULD_CLICK, today),
        "max_per_day": MAX_CLICKS_PER_DAY,
        "min_score": MIN_SCORE,
        "hours": f"{START_HOUR}:00-{END_HOUR}:00",
        "paused": pause_reason(session),
        "next_run_at": next_run_at(scheduler) if is_on(session) else None,
        "ran_today": _state(session, LAST_RUN) == today.isoformat(),
        "dry_ran_today": _state(session, LAST_DRY_RUN) == today.isoformat(),
        "eligible": len(eligible_jobs(session)),
        "log": list(reversed(json.loads(_state(session, LOG) or "[]")))[:10],
    }


# ---------- command line ----------


def login() -> None:
    """Open the browser on Instahyre's login page; you log in yourself, then close the window.
    The login stays in data/instahyre_profile (cookies only): your password is never stored by
    this app."""
    browser = PlaywrightBrowser()
    try:
        browser.page.goto(LOGIN_URL)
        log.info("Log in to Instahyre in the browser window, then CLOSE the window to finish.")
        browser.context.wait_for_event("close", timeout=0)
    finally:
        browser.close()
    log.info("Saved. The clicker now uses this login (data/instahyre_profile).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Instahyre 'Interested' clicker")
    parser.add_argument("--login", action="store_true", help="open the browser so you log in once")
    parser.add_argument("--dry-run-now", action="store_true", help="one dry run now (clicks nothing)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if args.login:
        login()
    elif args.dry_run_now:
        db.create_db_and_tables()
        log.info("Dry run: %s", json.dumps(run("manual", dry=True), indent=2, default=str))
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
