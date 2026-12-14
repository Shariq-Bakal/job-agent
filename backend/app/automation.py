"""Runs the whole job agent automatically, every SCHEDULE_HOURS (APScheduler).

One cycle = scrape -> filter -> draft + review -> check replies -> auto-send + follow-ups.
(Replies are checked BEFORE sending so that a fresh reply stops its follow-up.)

Rules:
  - Only one cycle at a time (_cycle_lock). A second one is skipped, not queued.
  - A failing step is logged and recorded; the other steps still run; the next cycle
    simply tries again.
  - Safety pauses survive a restart (AppState table) and need YOU to click Resume:
      LinkedIn login/captcha page  -> scraping paused
      LinkedIn "unusual traffic"   -> scraping paused for 48 hours (then it starts again)
      Gmail login refused          -> sending paused
      too many bounces in 24 h     -> sending paused

LinkedIn has its own safety rules: its own ON/OFF switch (separate from Automatic mode),
at most LINKEDIN_SCRAPES_PER_DAY (2) scrapes a day at random times, planned each night.
"""

import argparse
import imaplib
import itertools
import json
import logging
import random
import smtplib
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from datetime import time as clock_time
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlmodel import Session, func, select

from app import agent, db, inbox, instahyre, llm, mailer, notify, scraper, sources
from app.config import MAX_LINKEDIN_SEARCHES, settings
from app.models import AppState, AutomationRun, EmailDraft, Job, JobStatus, RawPost, Reply

log = logging.getLogger(__name__)

CYCLE_JOB, SUMMARY_JOB, PLAN_JOB = "cycle", "daily_summary", "plan_linkedin"
SOURCE_JOBS = {"remote": "sources_remote", "boards": "sources_boards", "alerts": "sources_alerts"}
BOARDS_JITTER_SECONDS = 30 * 60  # company boards: a different minute every day
SCRAPE_JOB_PREFIX = "scrape-"  # scrape-1, scrape-2: today's random LinkedIn scrape times
ENABLED, SCRAPE_PAUSED, SEND_PAUSED = "scheduler_enabled", "scrape_paused", "send_paused"
LINKEDIN_ON = "linkedin_enabled"  # "false" = the Dashboard's LinkedIn switch is OFF
SCRAPE_PAUSED_UNTIL = "scrape_paused_until"  # ISO time: the 48 h "unusual traffic" pause ends
LINKEDIN_RUNS = "linkedin_runs"  # "2026-12-12:1" = scrapes started today (local date)
SEND_RESUMED_AT = "send_resumed_at"  # bounces before I clicked Resume sending don't count again
MISFIRE_GRACE_SECONDS = 600  # a cycle missed while the laptop slept still runs if <10 min late
MAX_STEP_ERROR_CHARS = 300
MAX_GATE_REASON_CHARS = 500
MAX_RUN_ERROR_CHARS = 1000
RECENT_RUNS_SHOWN = 5
NOT_A_RECRUITER_ANSWER = ["auto_reply", "bounce"]

_cycle_lock = threading.Lock()
_scrape_run_lock = threading.Lock()  # a long scrape must not make the 2-hourly cycle skip
scheduler: BackgroundScheduler | None = None


@dataclass
class Deps:
    """The outside world. Tests replace these with fakes."""

    smtp_factory: mailer.SmtpFactory = smtplib.SMTP
    imap_factory: type[imaplib.IMAP4] = imaplib.IMAP4_SSL
    wait: mailer.Wait | None = None  # delay between emails (None = mailer's stoppable wait)
    scrape_sleep: Callable[[float], None] = time.sleep


StepResult = dict[str, Any]
Step = Callable[["Deps"], StepResult]


# ---------- small saved settings (on/off, paused reasons) ----------


def get_state(session: Session, key: str) -> str | None:
    """One saved value from the AppState table (None if unset)."""
    row = session.get(AppState, key)
    return row.value if row else None


def get_states(session: Session, keys: list[str]) -> dict[str, str | None]:
    """Several saved values in ONE query."""
    rows = session.exec(select(AppState).where(AppState.key.in_(keys))).all()
    values = {row.key: row.value for row in rows}
    return {key: values.get(key) for key in keys}


def set_state(session: Session, key: str, value: str | None) -> None:
    """Save one value in the AppState table."""
    row = session.get(AppState, key) or AppState(key=key)
    row.value = value
    session.add(row)
    session.commit()


def pause(session: Session, key: str, reason: str, title: str, what_to_do: str) -> None:
    """Pause scraping or sending and tell you (only once, not every run)."""
    if get_state(session, key):
        return
    set_state(session, key, reason)
    notify.notify(title, f"{reason}. {what_to_do}")


# ---------- the auto-send quality gate ----------


def _model_of(draft: EmailDraft | None) -> str | None:
    """'reviewer:groq:openai/gpt-oss-120b' -> 'groq:openai/gpt-oss-120b'"""
    return (draft.model_used or "").split(":", 1)[-1] if draft and draft.model_used else None


def auto_send_decision(v2: EmailDraft, v1: EmailDraft | None = None) -> tuple[bool, list[str]]:
    """Send by itself only if ALL are true, else the job waits for you (needs_review):
    the reviewer says job_fits_candidate, code_checks passed, the REVIEWER chain reviewed it
    (never its own writer), its score >= MIN_REVIEW_SCORE, and it found no made-up claims."""
    feedback = json.loads(v2.reviewer_feedback or "{}")
    reasons = []
    if feedback.get("job_fits_candidate") is not True:
        reasons.append("reviewer says the job doesn't fit the candidate")
    if feedback.get("code_check_problems"):
        reasons.append("code checks: " + "; ".join(feedback["code_check_problems"]))
    if not (v2.model_used or "").startswith("reviewer:"):
        reasons.append(f"not reviewed by the reviewer model ({v2.model_used})")
    if v1 is not None and _model_of(v1) == _model_of(v2):
        reasons.append(f"reviewed by the same model that wrote it ({_model_of(v2)})")
    if (v2.reviewer_score or 0) < settings.MIN_REVIEW_SCORE:
        reasons.append(f"reviewer score {v2.reviewer_score}/10 (needs {settings.MIN_REVIEW_SCORE})")
    if feedback.get("made_up_claims"):
        reasons.append("made-up claims: " + "; ".join(feedback["made_up_claims"]))
    return not reasons, reasons


def apply_gate(session: Session, job: Job, v2: EmailDraft, v1: EmailDraft | None = None) -> str:
    """Approve the job for auto-send, or park it in needs_review with the reasons."""
    ok, reasons = auto_send_decision(v2, v1)
    if ok:
        job.status, job.reject_reason = JobStatus.approved, None
    else:
        job.status, job.reject_reason = JobStatus.needs_review, "; ".join(reasons)[:MAX_GATE_REASON_CHARS]
    session.add(job)
    session.commit()
    return "auto_approved" if ok else "needs_review"


# ---------- the steps of one cycle ----------


# ---------- LinkedIn safety ----------


def _today() -> str:
    return datetime.now().date().isoformat()  # local date: "2 a day" means your day


def linkedin_runs_today(session: Session) -> int:
    day, _, count = (get_state(session, LINKEDIN_RUNS) or "").partition(":")
    return int(count) if day == _today() and count.isdigit() else 0


def count_linkedin_run(session: Session) -> None:
    set_state(session, LINKEDIN_RUNS, f"{_today()}:{linkedin_runs_today(session) + 1}")


def linkedin_block_reason(session: Session) -> str | None:
    """Why LinkedIn must NOT be scraped now, or None. Used by the scheduler, "Run now" and the
    Dashboard's Start scraping button alike."""
    states = get_states(session, [LINKEDIN_ON, SCRAPE_PAUSED, SCRAPE_PAUSED_UNTIL])
    if states[LINKEDIN_ON] == "false":
        return "LinkedIn scraping is switched OFF on the Dashboard"
    if until := states[SCRAPE_PAUSED_UNTIL]:
        end = datetime.fromisoformat(until)
        if end > datetime.now(UTC):
            local = end.astimezone().strftime("%a %d %b %H:%M")
            return f"scraping is paused until {local}: {states[SCRAPE_PAUSED]}"
        set_state(session, SCRAPE_PAUSED_UNTIL, None)  # the timed pause is over
        set_state(session, SCRAPE_PAUSED, None)
    elif states[SCRAPE_PAUSED]:
        return f"scraping is paused: {states[SCRAPE_PAUSED]}"
    done = linkedin_runs_today(session)
    if done >= settings.LINKEDIN_SCRAPES_PER_DAY:
        return f"LinkedIn was already scraped {done} time(s) today (max {settings.LINKEDIN_SCRAPES_PER_DAY})"
    return None


def start_linkedin_run(session: Session, searches: int) -> str | None:
    """Check the rules and mark a scrape as started. Returns why not, or None if it may start."""
    if reason := linkedin_block_reason(session):
        return reason
    if not scraper.try_start(searches):
        return "a scrape is already running"
    count_linkedin_run(session)
    return None


def pause_for_unusual_traffic(session: Session) -> None:
    """LinkedIn warned about unusual traffic: no LinkedIn for 48 hours, and tell me (Telegram)."""
    hours = settings.UNUSUAL_TRAFFIC_PAUSE_HOURS
    until = datetime.now(UTC) + timedelta(hours=hours)
    set_state(session, SCRAPE_PAUSED_UNTIL, until.isoformat())
    pause(
        session,
        SCRAPE_PAUSED,
        "LinkedIn detected unusual search traffic",
        "LinkedIn scraping stopped for 48 hours",
        f"No LinkedIn scraping until {until.astimezone().strftime('%a %d %b %H:%M')} "
        f"({hours} h). Use LinkedIn normally in your own browser meanwhile; scraping starts again by itself",
    )


def set_linkedin_enabled(on: bool) -> None:
    """The Dashboard's LinkedIn switch (separate from Automatic mode)."""
    with db.new_session() as session:
        set_state(session, LINKEDIN_ON, "true" if on else "false")
    log.info("LinkedIn scraping switched %s", "ON" if on else "OFF")


def pick_scrape_times(day: date, rng: random.Random | None = None) -> list[datetime]:
    """LINKEDIN_SCRAPES_PER_DAY random times between LINKEDIN_START_HOUR and LINKEDIN_END_HOUR
    (local time), at least LINKEDIN_MIN_GAP_HOURS apart."""
    rng = rng or random.Random()
    count = settings.LINKEDIN_SCRAPES_PER_DAY
    start = datetime.combine(day, clock_time(settings.LINKEDIN_START_HOUR)).astimezone()
    window = max(0.0, (settings.LINKEDIN_END_HOUR - settings.LINKEDIN_START_HOUR) * 3600.0)
    gap = settings.LINKEDIN_MIN_GAP_HOURS * 3600
    if count == 0 or window == 0:
        return []
    if count > 1 and gap * (count - 1) > window:
        gap = window / count  # the window is too small for the gap: spread them out instead
    for _ in range(200):
        seconds = sorted(rng.uniform(0, window) for _ in range(count))
        if all(b - a >= gap for a, b in itertools.pairwise(seconds)):
            break
    else:
        seconds = [i * window / count for i in range(count)]
    return [start + timedelta(seconds=round(x)) for x in seconds]


def plan_linkedin_day(rng: random.Random | None = None) -> list[datetime]:
    """Schedule today's LinkedIn scrapes at new random times (only those still ahead).
    Runs when the backend starts and every night at 00:05."""
    if scheduler is None:
        return []
    for job in scheduler.get_jobs():
        if job.id.startswith(SCRAPE_JOB_PREFIX):
            job.remove()
    now = datetime.now().astimezone()
    times = [t for t in pick_scrape_times(now.date(), rng) if t > now]
    with db.new_session() as session:
        on = get_state(session, ENABLED) == "true"
    for i, when in enumerate(times, 1):
        job = scheduler.add_job(_scheduled_scrape, DateTrigger(run_date=when), id=f"{SCRAPE_JOB_PREFIX}{i}")
        if not on:
            job.pause()
    log.info(
        "LinkedIn scrapes planned today: %s", ", ".join(t.strftime("%H:%M") for t in times) or "none left"
    )
    return times


SEARCH_OFFSET = "linkedin_search_offset"


def searches_this_run(session: Session) -> list[str]:
    """At most MAX_LINKEDIN_SEARCHES searches. A longer list is rotated, so every search
    is used within a day of runs, while one run never does more than the cap."""
    every = settings.all_searches
    if len(every) <= MAX_LINKEDIN_SEARCHES:
        return every
    start = int(get_state(session, SEARCH_OFFSET) or 0) % len(every)
    chosen = [every[(start + i) % len(every)] for i in range(MAX_LINKEDIN_SEARCHES)]
    set_state(session, SEARCH_OFFSET, str((start + MAX_LINKEDIN_SEARCHES) % len(every)))
    return chosen


def step_scrape(deps: Deps) -> StepResult:
    """Scrape LinkedIn if the LinkedIn rules allow it; pause scraping if LinkedIn shows a
    login/captcha page (until Resume) or an "unusual traffic" warning (48 hours)."""
    with db.new_session() as session:
        why_not = start_linkedin_run(session, min(len(settings.all_searches), MAX_LINKEDIN_SEARCHES))
        searches = [] if why_not else searches_this_run(session)
        session.commit()
    if why_not:
        return {"skipped": why_not}
    scraper.run_scrape(searches, sleep=deps.scrape_sleep)
    s = scraper.status
    if s.unusual_traffic:
        with db.new_session() as session:
            pause_for_unusual_traffic(session)
    elif s.blocked:
        with db.new_session() as session:
            pause(
                session,
                SCRAPE_PAUSED,
                "LinkedIn showed a login or captcha page",
                "LinkedIn scraping stopped",
                "Run 'python -m app.scraper --check-login' (or --login), then click "
                "Resume scraping on the Dashboard",
            )
    result = {
        "posts_found": s.posts_found,
        "jobs_created": s.jobs_created,
        "rejected": s.rejected,
        "duplicates": s.duplicates,
    }
    if s.error:
        result["error"] = s.error
    return result


def step_draft(deps: Deps) -> StepResult:
    """Draft up to MAX_DRAFTS_PER_RUN new jobs; with AUTO_SEND, run each through the gate."""
    counts: StepResult = {
        "drafted": 0,
        "rejected_by_ai": 0,
        "auto_approved": 0,
        "needs_review": 0,
        "failed": 0,
    }
    with db.new_session() as session:
        job_ids = session.exec(
            select(Job.id)
            .where(Job.status == JobStatus.new)
            .order_by(Job.id)
            .limit(settings.MAX_DRAFTS_PER_RUN)
        ).all()
    for job_id in job_ids:
        with db.new_session() as session:
            try:
                result = agent.run_pipeline(session, job_id)
            except (llm.LLMConfigError, agent.ProfileError) as exc:
                counts["error"] = str(exc)  # every job would fail the same way: stop here
                break
            except llm.LLMRateLimitError as exc:
                session.rollback()  # this job stays "new": the next run drafts it
                counts["rate_limited"] = str(exc)
                log.warning("Rate limited: drafting stops for this run (%s)", exc)
                break
            except (llm.LLMError, agent.PipelineError) as exc:
                session.rollback()
                counts["failed"] += 1
                log.warning("Drafting job %s failed: %s", job_id, exc)
                continue
            if result.rejected:
                counts["rejected_by_ai"] += 1
                continue
            counts["drafted"] += 1
            if settings.AUTO_SEND:
                counts[apply_gate(session, result.job, result.v2, result.v1)] += 1
    return counts


def step_replies(deps: Deps) -> StepResult:
    """Check Gmail for replies; pause sending if the IMAP login is refused."""
    try:
        result = inbox.check_inbox(deps.imap_factory)
    except inbox.InboxConfigError as exc:
        return {"skipped": str(exc)}
    except inbox.InboxAuthError as exc:
        with db.new_session() as session:
            pause(
                session,
                SEND_PAUSED,
                "Gmail refused the login (IMAP)",
                "Sending stopped",
                "Check GMAIL_APP_PASSWORD in backend/.env, then click Resume sending",
            )
        return {"error": str(exc)}
    with db.new_session() as session:
        check_bounce_rate(session)
    return result


def step_send(deps: Deps) -> StepResult:
    """Send approved jobs and due follow-ups (only with AUTO_SEND, and not while paused)."""
    if not settings.AUTO_SEND:
        return {"skipped": "AUTO_SEND is off (approve and send from the Dashboard)"}
    with db.new_session() as session:
        if check_bounce_rate(session) or get_state(session, SEND_PAUSED):
            return {"skipped": f"sending is paused: {get_state(session, SEND_PAUSED)}"}
    mailer.check_config()  # e.g. resume missing: raises, the step is marked as failed
    if not mailer.try_start():
        return {"skipped": "a send run is already going"}
    mailer.run_queue(smtp_factory=deps.smtp_factory, wait=deps.wait, followups=True)
    s = mailer.status
    with db.new_session() as session:
        if s.auth_failed:
            pause(
                session,
                SEND_PAUSED,
                "Gmail refused the login (SMTP)",
                "Sending stopped",
                "Check GMAIL_APP_PASSWORD in backend/.env, then click Resume sending",
            )
        check_bounce_rate(session)
    return {
        "sent": s.sent,
        "followups_sent": s.followups_sent,
        "bounced": s.bounced,
        "skipped": len(s.skipped),
        "stopped_reason": s.stopped_reason,
        "dry_run": settings.DRY_RUN,
    }


def bounce_pause_reason(rate: float, bounced: int, sent: int) -> str | None:
    """Why sending should pause, or None: at least MIN_BOUNCES_TO_PAUSE (3) bounces in 24 h
    AND a bounce rate above MAX_BOUNCE_RATE (5 %)."""
    if bounced >= settings.MIN_BOUNCES_TO_PAUSE and rate > settings.MAX_BOUNCE_RATE:
        return (
            f"{bounced} bounced of {sent} sent in 24 h ({rate:.0%}; pauses at "
            f"{settings.MIN_BOUNCES_TO_PAUSE}+ bounces and over {settings.MAX_BOUNCE_RATE:.0%})"
        )
    return None


def check_bounce_rate(session: Session) -> bool:
    """Pause sending if too many emails bounced in the last 24 h (counted from the last
    "Resume sending" click, if that is later). True = paused now."""
    resumed = get_state(session, SEND_RESUMED_AT)
    since = datetime.fromisoformat(resumed) if resumed else None
    rate, bounced, sent = mailer.bounce_rate(session, since)
    reason = bounce_pause_reason(rate, bounced, sent)
    if reason:
        reason += ". Bounced: " + "; ".join(mailer.bounced_jobs(session, since))
        pause(
            session,
            SEND_PAUSED,
            reason,
            "Sending stopped",
            "Too many bad addresses hurt your Gmail reputation. "
            "Check the bounced jobs, then click Resume sending",
        )
        return True
    return False


STEPS = [("scrape", step_scrape), ("draft", step_draft), ("replies", step_replies), ("send", step_send)]
SCRAPE_STEPS = STEPS[:1]  # LINKEDIN_SCRAPES_PER_DAY times a day, at random times
CYCLE_STEPS = STEPS[1:]  # every SCHEDULE_HOURS; "Run now" runs all of STEPS


def run_cycle(
    trigger: str = "schedule", deps: Deps | None = None, steps: list[tuple[str, Step]] | None = None
) -> int | None:
    """Run the steps once (all by default). Returns the AutomationRun id, or None if a run of
    the same kind (scrape-only, or a cycle) is already going."""
    steps = steps or STEPS
    lock = _scrape_run_lock if steps == SCRAPE_STEPS else _cycle_lock
    if not lock.acquire(blocking=False):
        log.info("Cycle skipped (%s): another one is still running", trigger)
        return None
    deps = deps or Deps()
    try:
        with db.new_session() as session:
            run = AutomationRun(trigger=trigger)
            session.add(run)
            session.commit()
            run_id = run.id
        log.info(
            "Cycle %s started (%s) DRY_RUN=%s AUTO_SEND=%s",
            run_id,
            trigger,
            settings.DRY_RUN,
            settings.AUTO_SEND,
        )
        results: dict[str, StepResult] = {}
        try:
            for name, step in steps:
                results[name] = _run_step(run_id, name, step, deps)
        except BaseException as exc:  # shutdown in the middle of a step: still record the run
            _finish_run(run_id, results, [f"stopped: {type(exc).__name__}"])
            raise
        errors = [f"{name}: {result['error']}" for name, result in results.items() if "error" in result]
        _finish_run(run_id, results, errors)
        log.info("Cycle %s finished ok=%s", run_id, not errors)
        return run_id
    finally:
        lock.release()


def _run_step(run_id: int, name: str, step: Step, deps: Deps) -> StepResult:
    """Run one step and time it; an exception becomes {"error": ...} so later steps still run."""
    started = time.monotonic()
    try:
        result = step(deps)
    except Exception as exc:  # one broken step must not stop the others
        log.exception("Cycle %s: step %s failed", run_id, name)
        result = {"error": f"{type(exc).__name__}: {exc}"[:MAX_STEP_ERROR_CHARS]}
    result["seconds"] = round(time.monotonic() - started, 1)
    log.info("Cycle %s: step %-7s %s", run_id, name, result)
    return result


def _finish_run(run_id: int, results: dict[str, StepResult], errors: list[str]) -> None:
    """Save the step results on the AutomationRun row."""
    with db.new_session() as session:
        run = session.get(AutomationRun, run_id)
        run.finished_at = datetime.now(UTC)
        run.ok = not errors
        run.results = json.dumps(results, default=str)
        run.error = " | ".join(errors)[:MAX_RUN_ERROR_CHARS] or None
        session.add(run)
        session.commit()


INTERRUPTED_ERROR = "interrupted by restart"


def mark_interrupted_runs() -> int:
    """At startup no run can be going yet: any run without a finish time was cut off when the
    app stopped. Mark it failed so the Dashboard doesn't show it as running forever."""
    with db.new_session() as session:
        runs = session.exec(select(AutomationRun).where(AutomationRun.finished_at.is_(None))).all()
        for run in runs:
            run.finished_at = datetime.now(UTC)
            run.ok = False
            run.error = INTERRUPTED_ERROR
            session.add(run)
        session.commit()
    if runs:
        log.warning("Marked %d unfinished run(s) as %r", len(runs), INTERRUPTED_ERROR)
    return len(runs)


# ---------- daily summary ----------


def daily_summary() -> dict[str, int]:
    """Count today's posts, emails, replies and interviews, and send them as one notification."""
    start = mailer.start_of_today()
    with db.new_session() as session:
        # Both reply numbers in one pass over today's replies (COUNT ... FILTER).
        replies, interviews = session.exec(
            select(
                func.count().filter(Reply.label.not_in(NOT_A_RECRUITER_ANSWER)),
                func.count().filter(Reply.label == "interview"),
            ).where(Reply.received_at >= start)
        ).one()
        summary = {
            "posts_found": session.exec(
                select(func.count()).select_from(RawPost).where(RawPost.scraped_at >= start)
            ).one(),
            "emails_sent": mailer.sent_today(session),
            "replies": replies,
            "interviews": interviews,
        }
    dry = " (dry run)" if settings.DRY_RUN else ""
    notify.notify(
        "Job Agent daily summary",
        f"Posts found: {summary['posts_found']}\nEmails sent{dry}: {summary['emails_sent']}\n"
        f"Replies: {summary['replies']}\nInterviews: {summary['interviews']}",
    )
    return summary


# ---------- the scheduler ----------


def _scheduled_cycle() -> None:
    try:
        run_cycle("schedule", steps=CYCLE_STEPS)
    except Exception:  # the scheduler thread must survive: logged, and the next run tries again
        log.exception("Scheduled cycle crashed")


def _scheduled_scrape() -> None:
    try:
        run_cycle("schedule-scrape", steps=SCRAPE_STEPS)
    except Exception:  # the scheduler thread must survive
        log.exception("Scheduled scrape crashed")


def source_triggers() -> dict:
    """When each group of other job sources runs."""
    return {
        "remote": IntervalTrigger(hours=settings.REMOTE_BOARDS_EVERY_HOURS),
        "boards": CronTrigger(hour=settings.COMPANY_BOARDS_HOUR, minute=0, jitter=BOARDS_JITTER_SECONDS),
        "alerts": IntervalTrigger(hours=settings.JOB_ALERTS_EVERY_HOURS),
    }


def _scheduled_sources(group: str) -> None:
    try:
        sources.run_group(group)
    except Exception:  # the scheduler thread must survive
        log.exception("Scheduled %s sources crashed", group)


def start_scheduler() -> None:
    """Called once when the backend starts. Jobs start paused if the switch is off."""
    global scheduler
    scheduler = BackgroundScheduler(
        job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": MISFIRE_GRACE_SECONDS}
    )
    scheduler.add_job(_scheduled_cycle, IntervalTrigger(hours=settings.SCHEDULE_HOURS), id=CYCLE_JOB)
    scheduler.add_job(daily_summary, CronTrigger(hour=settings.DAILY_SUMMARY_HOUR, minute=0), id=SUMMARY_JOB)
    scheduler.add_job(plan_linkedin_day, CronTrigger(hour=0, minute=5), id=PLAN_JOB)  # new random times
    # Other job sources: they find jobs only (new jobs with an email are drafted by the cycle)
    for group, trigger in source_triggers().items():
        scheduler.add_job(_scheduled_sources, trigger, args=[group], id=SOURCE_JOBS[group])
    # Instahyre clicker: one random time a day; it has its own switch (app/instahyre.py)
    scheduler.add_job(
        instahyre.plan_day, CronTrigger(hour=0, minute=10), args=[scheduler], id=instahyre.PLAN_JOB_ID
    )
    scheduler.start()
    with db.new_session() as session:
        _apply_switch(get_state(session, ENABLED) == "true")
    plan_linkedin_day()
    instahyre.plan_day(scheduler)


def stop_scheduler() -> None:
    """Called when the backend stops."""
    if scheduler and scheduler.running:
        scheduler.shutdown(wait=False)


def _apply_switch(on: bool) -> None:
    """Pause or resume the scheduled jobs."""
    if scheduler is None:
        return
    for job in scheduler.get_jobs():  # the cycle, the summary, the planner and today's scrapes
        if not job.id.startswith("instahyre"):  # the Instahyre clicker has its own switch
            (job.resume if on else job.pause)()


def set_enabled(on: bool) -> None:
    """Turn the scheduler on or off (saved, so it survives a restart)."""
    with db.new_session() as session:
        set_state(session, ENABLED, "true" if on else "false")
    _apply_switch(on)
    log.info("Scheduler switched %s", "ON" if on else "OFF")


def resume(what: str) -> None:
    """Clear a safety pause: what = 'scrape' or 'send'."""
    with db.new_session() as session:
        set_state(session, SCRAPE_PAUSED if what == "scrape" else SEND_PAUSED, None)
        if what == "scrape":
            set_state(session, SCRAPE_PAUSED_UNTIL, None)
        if what == "send":  # the bounces I just looked at must not pause sending again
            set_state(session, SEND_RESUMED_AT, datetime.now(UTC).isoformat())


def run_now() -> bool:
    """Start one cycle in a background thread. False if one is already running."""
    if _cycle_lock.locked():
        return False
    threading.Thread(target=run_cycle, args=("manual",), daemon=True).start()
    return True


def _next_run(job_id: str) -> datetime | None:
    job = scheduler.get_job(job_id) if scheduler else None
    return job.next_run_time if job else None


def next_scrape_at() -> datetime | None:
    """The next of today's planned LinkedIn scrapes (None if none is left or all are paused)."""
    if scheduler is None:
        return None
    times = [j.next_run_time for j in scheduler.get_jobs() if j.id.startswith(SCRAPE_JOB_PREFIX)]
    return min((t for t in times if t), default=None)


def get_status(session: Session) -> dict[str, Any]:
    """Everything the Dashboard's Automation card shows."""
    runs = session.exec(
        select(AutomationRun).order_by(AutomationRun.id.desc()).limit(RECENT_RUNS_SHOWN)
    ).all()
    states = get_states(session, [ENABLED, SCRAPE_PAUSED, SEND_PAUSED, LINKEDIN_ON, SCRAPE_PAUSED_UNTIL])
    return {
        "enabled": states[ENABLED] == "true",
        "running": _cycle_lock.locked() or _scrape_run_lock.locked(),
        "scheduler_started": bool(scheduler and scheduler.running),
        "next_run_at": _next_run(CYCLE_JOB),
        "next_scrape_at": next_scrape_at(),
        "next_summary_at": _next_run(SUMMARY_JOB),
        "interval_hours": settings.SCHEDULE_HOURS,
        "linkedin_enabled": states[LINKEDIN_ON] != "false",
        "linkedin_scrapes_per_day": settings.LINKEDIN_SCRAPES_PER_DAY,
        "linkedin_runs_today": linkedin_runs_today(session),
        "scrape_paused_until": states[SCRAPE_PAUSED_UNTIL],
        "auto_send": settings.AUTO_SEND,
        "dry_run": settings.DRY_RUN,
        "scrape_paused": states[SCRAPE_PAUSED],
        "send_paused": states[SEND_PAUSED],
        "runs": [
            {
                "id": r.id,
                "trigger": r.trigger,
                "started_at": r.started_at,
                "finished_at": r.finished_at,
                "ok": r.ok,
                "error": r.error,
                "results": json.loads(r.results or "{}"),
            }
            for r in runs
        ],
        "notifications": list(reversed(notify.recent)),
    }


def main() -> None:
    """One cycle in the terminal, with the log on screen:  python -m app.automation --run-once"""
    parser = argparse.ArgumentParser(description="Job Agent automation")
    parser.add_argument("--run-once", action="store_true", help="run one full cycle now")
    parser.add_argument("--summary", action="store_true", help="send today's summary now")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    db.create_db_and_tables()
    if args.run_once:
        run_cycle("manual")
    elif args.summary:
        log.info("Summary: %s", daily_summary())
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
