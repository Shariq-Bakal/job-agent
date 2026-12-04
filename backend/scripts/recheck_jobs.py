"""Re-run the job filters on jobs that are not sent yet (new, drafted, needs_review, approved).

    cd backend && .venv/bin/python -m scripts.recheck_jobs            # rules + AI check
    cd backend && .venv/bin/python -m scripts.recheck_jobs --no-ai    # rules only (no tokens)
    cd backend && .venv/bin/python -m scripts.recheck_jobs --ids 30,178   # only these jobs

Layer 1: the rule filter (filters.evaluate_post + the AI-extracted role title if known).
Layer 2: the AI relevance check (agent.classify_post) for jobs that pass layer 1.
A job that fails is set to "rejected" with the reason ("recheck: ..."). Its drafts are kept.
Nothing is ever sent.
"""
import logging
import re
import sys
from collections import Counter
from dataclasses import dataclass

from sqlmodel import select

from app import agent, db, llm
from app.config import settings
from app.filters import evaluate_post, role_problem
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
                    reason = agent._apply_classification(job, agent.classify_post(text))
                except llm.LLMError as exc:
                    session.rollback()
                    session.refresh(job)
                    not_checked.append((Row.of(job), str(exc)))
                    if isinstance(exc, llm.LLMExhaustedError):
                        use_ai = False   # every model is out for today: the rest get rules only
                    kept.append(Row.of(job))
                    continue
            if reason:
                job.status, job.reject_reason = JobStatus.rejected, f"recheck: {reason}"[:300]
            session.add(job)
            session.commit()
            session.refresh(job)
            (rejected if reason else kept).append(Row.of(job))
        return {"checked": len(jobs), "kept": kept, "rejected": rejected, "not_checked": not_checked}


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    db.create_db_and_tables()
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
        print(f"  #{j.id:<4} [{j.status}] {j.role or '(no title yet)'} | {j.company or '?'} | {j.location or '?'}")
    for j, why in r["not_checked"]:  # noqa: B007
        print(f"  NOTE #{j.id}: AI check skipped ({why[:100]})")


if __name__ == "__main__":
    main()
