"""Re-run the job filters on jobs that are not sent yet (new, drafted, needs_review, approved).

    cd backend && .venv/bin/python -m scripts.recheck_jobs            # rules + AI check
    cd backend && .venv/bin/python -m scripts.recheck_jobs --no-ai    # rules only (no tokens)
    cd backend && .venv/bin/python -m scripts.recheck_jobs --ids 30,178   # only these jobs
    cd backend && .venv/bin/python -m scripts.recheck_jobs --rejected     # restore wrongly rejected jobs
    cd backend && .venv/bin/python -m scripts.recheck_jobs --location     # after ALLOWED_LOCATIONS changed
    cd backend && .venv/bin/python -m scripts.recheck_jobs --tags         # fill Job.tags from the posts

Layer 1: the rule filter (filters.evaluate_post + the AI-extracted role title if known).
Layer 2: the AI relevance check (agent.classify_post) for jobs that pass layer 1.
A job that fails is set to "rejected" with the reason ("recheck: ..."). Its drafts are kept.
Nothing is ever sent.

--rejected (rules only, no tokens): looks at jobs rejected by the RULES before the current
filters (e.g. LinkedIn "bold" text that the old checks could not read). A job that now
passes is set back to "new" so it goes through the AI check when it is drafted. Never
restored: jobs the old scripts already emailed, jobs you rejected, jobs the AI rejected,
and anything whose email is already contacted.
"""

import logging
import re
import sys
from collections import Counter
from dataclasses import dataclass

from sqlmodel import or_, select

from app import agent, db, llm, old_sent
from app.config import settings
from app.filters import evaluate_post, role_problem, tags_text
from app.models import Job, JobStatus, RawPost

STATUSES = [JobStatus.new, JobStatus.drafted, JobStatus.needs_review, JobStatus.approved]


@dataclass
class Row:
    """A plain copy of the job for the report (safe after the session closes)."""

    id: int
    status: str
    role: str | None
    company: str | None
    location: str | None
    reject_reason: str | None

    @classmethod
    def of(cls, job: Job) -> "Row":
        return cls(job.id, job.status.value, job.role, job.company, job.location, job.reject_reason)


def category(reason: str) -> str:
    """'recheck: not a developer role: Technical Writer (...)' -> 'not a developer role'"""
    reason = reason.removeprefix("recheck: ")
    if reason.startswith("ai: "):
        return "ai: " + reason[4:].split(":")[0]
    return re.split(r":|\(", reason)[0].strip()


def recheck(use_ai: bool = True, ids: list[int] | None = None) -> dict:
    kept, rejected, not_checked = [], [], []
    with db.new_session() as session:
        query = select(Job).where(Job.status.in_(STATUSES)).order_by(Job.id)
        if ids:
            query = query.where(Job.id.in_(ids))
        jobs = session.exec(query).all()
        for job in jobs:
            raw = session.get(RawPost, job.raw_post_id) if job.raw_post_id else None
            text = raw.text if raw else ""
            extra = f"{raw.author or ''} {raw.headline or ''}" if raw else ""
            result = evaluate_post(text, settings, extra_text=extra)
            reason = result.reason or role_problem(text, job.role)
            if not reason and use_ai and text:
                try:
                    reason = agent.classify_and_check(job, text)
                except llm.LLMError as exc:
                    session.rollback()
                    session.refresh(job)
                    not_checked.append((Row.of(job), str(exc)))
                    if isinstance(exc, llm.LLMExhaustedError):
                        use_ai = False  # every model is out for today: the rest get rules only
                    kept.append(Row.of(job))
                    continue
            if reason:
                job.status, job.reject_reason = JobStatus.rejected, f"recheck: {reason}"[:300]
            session.add(job)
            session.commit()
            session.refresh(job)
            (rejected if reason else kept).append(Row.of(job))
        return {"checked": len(jobs), "kept": kept, "rejected": rejected, "not_checked": not_checked}


LOCATION_REASONS = ("%onsite outside%", "%ai: location%")


def recheck_location(use_ai: bool = True) -> dict:
    """Jobs rejected ONLY because of where they are (rules or AI), checked again with the
    current ALLOWED_LOCATIONS: rules first, then the AI check (same as drafting would).
    Passing jobs go back to "new"; the rest keep their status with the new reason."""
    restored, still = [], Counter()
    with db.new_session() as session:
        query = (
            select(Job)
            .where(Job.status == JobStatus.rejected)
            .where(or_(*[Job.reject_reason.like(r) for r in LOCATION_REASONS]))
            .order_by(Job.id)
        )
        jobs = session.exec(query).all()
        for job in jobs:
            raw = session.get(RawPost, job.raw_post_id) if job.raw_post_id else None
            text = raw.text if raw else ""
            reason = None if text else "no saved post"
            if text:
                result = evaluate_post(text, settings, extra_text=f"{raw.author or ''} {raw.headline or ''}")
                reason = result.reason or role_problem(text, job.role)
            if not reason and old_sent.emailed_by_old_script(session, job.email):
                reason = old_sent.OLD_SCRIPT_REASON
            if not reason and use_ai:
                try:
                    reason = agent.classify_and_check(job, text)
                except llm.LLMError as exc:
                    session.rollback()
                    reason = f"AI check failed, try again later: {exc}"[:200]
                    use_ai = not isinstance(exc, llm.LLMExhaustedError)
            if reason:
                still[category(reason)] += 1
                session.rollback()
                continue
            before = job.reject_reason
            job.status, job.reject_reason = JobStatus.new, None
            session.add(job)
            session.commit()
            session.refresh(job)
            restored.append((Row.of(job), before))
        return {"checked": len(jobs), "restored": restored, "still": still}


def main_location() -> None:
    r = recheck_location()
    print(
        f"Re-checked {r['checked']} job(s) rejected for location: restored {len(r['restored'])}, "
        f"still rejected {r['checked'] - len(r['restored'])}\n"
    )
    print("Still rejected, by reason:")
    for reason, n in r["still"].most_common():
        print(f"  {n:>3}  {reason}")
    print("\nRestored to 'new':")
    for j, before in r["restored"]:
        print(
            f"  #{j.id:<4} {j.role or '?'} | {j.company or '?'} | {j.location or '?'}   (was: {before[:70]})"
        )


# Rejections that a rules-only re-check must never undo.
KEEP_REJECTED = (old_sent.OLD_SCRIPT_REASON, "rejected by me", "ai:", "recheck:")


def recheck_rejected() -> dict:
    restored, still = [], Counter()
    with db.new_session() as session:
        jobs = session.exec(select(Job).where(Job.status == JobStatus.rejected).order_by(Job.id)).all()
        jobs = [j for j in jobs if not (j.reject_reason or "").startswith(KEEP_REJECTED)]
        for job in jobs:
            raw = session.get(RawPost, job.raw_post_id) if job.raw_post_id else None
            if not raw:
                still["no saved post"] += 1
                continue
            result = evaluate_post(raw.text, settings, extra_text=f"{raw.author or ''} {raw.headline or ''}")
            reason = result.reason or role_problem(raw.text, job.role)
            if not reason and old_sent.emailed_by_old_script(session, job.email):
                reason = old_sent.OLD_SCRIPT_REASON
            if reason:
                still[category(reason)] += 1
                continue
            before = job.reject_reason
            job.status, job.reject_reason = JobStatus.new, None
            job.tags = tags_text(raw.text)
            session.add(job)
            session.commit()
            session.refresh(job)
            restored.append((Row.of(job), before))
        return {"checked": len(jobs), "restored": restored, "still": still}


def main_rejected() -> None:
    r = recheck_rejected()
    print(
        f"Re-checked {r['checked']} rule-rejected job(s) (rules only): "
        f"restored {len(r['restored'])}, still rejected {r['checked'] - len(r['restored'])}\n"
    )
    print("Still rejected, by reason:")
    for reason, n in r["still"].most_common():
        print(f"  {n:>3}  {reason}")
    print("\nRestored to 'new' (please check these):")
    for j, before in r["restored"]:
        print(
            f"  #{j.id:<4} {j.role or '(no title yet)'} | {j.company or '?'} | {j.location or '?'}"
            f"   (was: {before})"
        )


def retag() -> Counter:
    """Set Job.tags ("bond, stipend, training") from each job's saved post. No tokens."""
    counts: Counter = Counter()
    with db.new_session() as session:
        rows = session.exec(select(Job, RawPost).where(Job.raw_post_id == RawPost.id)).all()
        for job, raw in rows:
            tags = tags_text(raw.text)
            if tags != job.tags:
                job.tags = tags
                session.add(job)
            counts.update(tags.split(", ") if tags else ["(none)"])
        session.commit()
    return counts


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    db.create_db_and_tables()
    if "--rejected" in sys.argv:
        return main_rejected()
    if "--location" in sys.argv:
        return main_location()
    if "--tags" in sys.argv:
        return print("Jobs per tag:", dict(retag().most_common()))
    ids = None
    if "--ids" in sys.argv:
        ids = [int(x) for x in sys.argv[sys.argv.index("--ids") + 1].split(",")]
    r = recheck(use_ai="--no-ai" not in sys.argv, ids=ids)
    print(f"Checked {r['checked']} job(s): kept {len(r['kept'])}, rejected {len(r['rejected'])}\n")
    print("Rejected, by reason:")
    for reason, n in Counter(category(j.reject_reason) for j in r["rejected"]).most_common():
        print(f"  {n:>3}  {reason}")
    print("\nRejected jobs:")
    for j in r["rejected"]:
        print(f"  #{j.id:<4} {j.reject_reason.removeprefix('recheck: ')[:110]}")
    print("\nKept jobs (please check these):")
    for j in r["kept"]:
        where = f"{j.company or '?'} | {j.location or '?'}"
        print(f"  #{j.id:<4} [{j.status}] {j.role or '(no title yet)'} | {where}")
    for j, why in r["not_checked"]:
        print(f"  NOTE #{j.id}: AI check skipped ({why[:100]})")


if __name__ == "__main__":
    main()
