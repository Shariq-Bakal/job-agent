"""Runs the whole job agent automatically, every SCHEDULE_HOURS (APScheduler).

One cycle = scrape -> filter -> draft + review -> check replies -> auto-send + follow-ups.
(Replies are checked BEFORE sending so that a fresh reply stops its follow-up.)

Rules:
  - Only one cycle at a time (_cycle_lock). A second one is skipped, not queued.
  - A failing step is logged and recorded; the other steps still run; the next cycle
    simply tries again.
  - Safety pauses survive a restart (AppState table) and need YOU to click Resume:
      LinkedIn login/captcha page  -> scraping paused
      Gmail login refused          -> sending paused
      bounce rate > MAX_BOUNCE_RATE in 24 h -> sending paused
"""

import argparse
import imaplib
import json
import logging
import smtplib
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlmodel import Session, func, select

from app import agent, db, inbox, llm, mailer, notify, scraper
from app.config import settings
from app.models import AppState, AutomationRun, EmailDraft, Job, JobStatus, RawPost, Reply

log = logging.getLogger(__name__)

CYCLE_JOB, SCRAPE_JOB, SUMMARY_JOB = "cycle", "scrape", "daily_summary"
ENABLED, SCRAPE_PAUSED, SEND_PAUSED = "scheduler_enabled", "scrape_paused", "send_paused"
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


def step_scrape(deps: Deps) -> StepResult:
    """Scrape LinkedIn unless paused; pause scraping if LinkedIn shows a login/captcha page."""
    with db.new_session() as session:
        paused = get_state(session, SCRAPE_PAUSED)
    if paused:
        return {"skipped": f"scraping is paused: {paused}"}
    if not scraper.try_start(len(settings.searches)):
        return {"skipped": "a scrape is already running"}
    scraper.run_scrape(settings.searches, sleep=deps.scrape_sleep)
    s = scraper.status
    if s.blocked:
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
    """Why sending should pause, or None.
    - at least BOUNCE_RATE_MIN_SENT (20) sent in 24 h: the 5 % rule
    - fewer sent: only after MAX_BOUNCES_FEW_SENT (3) bounces (1 of 9 is bad luck, not a pattern)"""
    if sent >= settings.BOUNCE_RATE_MIN_SENT:
        if bounced and rate > settings.MAX_BOUNCE_RATE:
            return (
                f"Bounce rate {rate:.0%} ({bounced} bounced of {sent} sent in 24 h, "
                f"limit {settings.MAX_BOUNCE_RATE:.0%})"
            )
        return None
    if bounced >= settings.MAX_BOUNCES_FEW_SENT:
        return (
            f"{bounced} bounces in 24 h ({sent} sent; under {settings.BOUNCE_RATE_MIN_SENT} sent "
            f"the limit is {settings.MAX_BOUNCES_FEW_SENT} bounces)"
        )
    return None


def check_bounce_rate(session: Session) -> bool:
    """Pause sending if too many emails bounced in the last 24 h (counted from the last
    "Resume sending" click, if that is later). True = paused now."""
    resumed = get_state(session, SEND_RESUMED_AT)
    rate, bounced, sent = mailer.bounce_rate(session, datetime.fromisoformat(resumed) if resumed else None)
    reason = bounce_pause_reason(rate, bounced, sent)
    if reason:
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
SCRAPE_STEPS = STEPS[:1]  # every SCRAPE_EVERY_HOURS + a random delay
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
        results = {name: _run_step(run_id, name, step, deps) for name, step in steps}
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


def start_scheduler() -> None:
    """Called once when the backend starts. Jobs start paused if the switch is off."""
    global scheduler
    scheduler = BackgroundScheduler(
        job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": MISFIRE_GRACE_SECONDS}
    )
    scheduler.add_job(_scheduled_cycle, IntervalTrigger(hours=settings.SCHEDULE_HOURS), id=CYCLE_JOB)
    scrape_every = IntervalTrigger(
        hours=settings.SCRAPE_EVERY_HOURS, jitter=settings.SCRAPE_DELAY_MAX_MINUTES * 60
    )  # jitter = a random 0..N s added to each run time
    scheduler.add_job(_scheduled_scrape, scrape_every, id=SCRAPE_JOB)
    scheduler.add_job(daily_summary, CronTrigger(hour=settings.DAILY_SUMMARY_HOUR, minute=0), id=SUMMARY_JOB)
    scheduler.start()
    with db.new_session() as session:
        _apply_switch(get_state(session, ENABLED) == "true")


def stop_scheduler() -> None:
    """Called when the backend stops."""
    if scheduler and scheduler.running:
        scheduler.shutdown(wait=False)


def _apply_switch(on: bool) -> None:
    """Pause or resume the scheduled jobs."""
    if scheduler is None:
        return
    for job_id in (CYCLE_JOB, SCRAPE_JOB, SUMMARY_JOB):
        (scheduler.resume_job if on else scheduler.pause_job)(job_id)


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


def get_status(session: Session) -> dict[str, Any]:
    """Everything the Dashboard's Automation card shows."""
    runs = session.exec(
        select(AutomationRun).order_by(AutomationRun.id.desc()).limit(RECENT_RUNS_SHOWN)
    ).all()
    states = get_states(session, [ENABLED, SCRAPE_PAUSED, SEND_PAUSED])
    return {
        "enabled": states[ENABLED] == "true",
        "running": _cycle_lock.locked() or _scrape_run_lock.locked(),
        "scheduler_started": bool(scheduler and scheduler.running),
        "next_run_at": _next_run(CYCLE_JOB),
        "next_scrape_at": _next_run(SCRAPE_JOB),
        "next_summary_at": _next_run(SUMMARY_JOB),
        "interval_hours": settings.SCHEDULE_HOURS,
        "scrape_interval_hours": settings.SCRAPE_EVERY_HOURS,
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
