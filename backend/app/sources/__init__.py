"""Job sources other than LinkedIn. They only FIND jobs: nothing is ever submitted on a website.

Groups, each run on its own schedule (see automation.start_scheduler):
  remote  - Himalayas, RemoteOK, Remotive, Jobicy, We Work Remotely   every 6 hours
  boards  - company career pages on Greenhouse, Lever, Ashby           once a day
  alerts  - job-alert emails in Gmail (read-only)                      every few hours
"""

import json
import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime

from app import db, notify
from app.models import AppState
from app.sources.common import Fetcher, IngestCounts, Listing, ingest

log = logging.getLogger(__name__)

Source = Callable[[Fetcher], list[Listing]]
LAST_RUN_KEY = "SOURCE_LAST:"  # AppState key prefix: what each source's last run found
MAX_ERROR_CHARS = 300

_locks = {"remote": threading.Lock(), "boards": threading.Lock(), "alerts": threading.Lock()}


def sources_of(group: str) -> dict[str, Source]:
    if group == "remote":
        from app.sources.remote import REMOTE_SOURCES

        return REMOTE_SOURCES
    if group == "boards":
        from app.sources.boards import BOARD_SOURCES

        return BOARD_SOURCES
    if group == "alerts":
        from app.sources.alerts import ALERT_SOURCES

        return ALERT_SOURCES
    raise ValueError(f"unknown source group: {group}")


def run_group(group: str, only: list[str] | None = None, fetcher: Fetcher | None = None) -> dict[str, dict]:
    """Fetch every source of the group, then filter + save. One broken source doesn't stop
    the others. Returns {source: counts or {"error": ...}}. Skipped if already running."""
    lock = _locks[group]
    if not lock.acquire(blocking=False):
        log.info("Sources %s: already running, skipped", group)
        return {}
    own_fetcher = fetcher is None
    fetcher = fetcher or Fetcher()
    results: dict[str, dict] = {}
    try:
        for name, source in sources_of(group).items():
            if only and name not in only:
                continue
            results[name] = run_source(name, source, fetcher)
    finally:
        if own_fetcher:
            fetcher.close()
        lock.release()
    _tell_me(results)
    return results


def run_source(name: str, source: Source, fetcher: Fetcher) -> dict:
    started = datetime.now(UTC)
    try:
        listings = source(fetcher)
        with db.new_session() as session:
            counts = ingest(session, listings)
        result = counts.as_dict()
    except Exception as exc:  # one website down must not stop the others
        log.exception("Source %s failed", name)
        result = {"error": f"{type(exc).__name__}: {exc}"[:MAX_ERROR_CHARS]}
    result["at"] = started.isoformat(timespec="seconds")
    log.info("Source %s: %s", name, result)
    with db.new_session() as session:
        row = session.get(AppState, LAST_RUN_KEY + name) or AppState(key=LAST_RUN_KEY + name)
        row.value = json.dumps(result)
        session.add(row)
        session.commit()
    return result


def _tell_me(results: dict[str, dict]) -> None:
    """One Telegram line when a run found new jobs."""
    total = IngestCounts()
    for result in results.values():
        if "error" not in result:
            total.emailed += result["emailed"]
            total.apply_manually += result["apply_manually"]
    if total.emailed or total.apply_manually:
        notify.notify(
            "New jobs from websites",
            f"{total.emailed} with a recruiter email (the agent will write to them), "
            f"{total.apply_manually} to apply on the website (Jobs > apply manually).",
        )


def last_runs() -> dict[str, dict]:
    """Every source's last result, for the Dashboard."""
    from sqlmodel import select

    with db.new_session() as session:
        rows = session.exec(select(AppState).where(AppState.key.startswith(LAST_RUN_KEY))).all()
    return {row.key.removeprefix(LAST_RUN_KEY): json.loads(row.value or "{}") for row in rows}
