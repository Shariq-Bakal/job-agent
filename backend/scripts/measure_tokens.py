"""Measure AI tokens per email with the CURRENT pipeline, on jobs that are already drafted.

    cd backend && .venv/bin/python -m scripts.measure_tokens

MEASURE-ONLY: it runs classify -> write -> review (-> round 2) with the real models,
but saves NOTHING: no drafts are replaced, no job status changes. (The tokens it uses do
count toward today's free-tier limits and appear in the Dashboard's usage panel.)
"""

import logging
import sys

from sqlmodel import select

from app import agent, db, llm
from app.models import Job, JobStatus, RawPost


def measure_job(session, job: Job) -> dict:
    probe = Job(**job.model_dump())  # a detached copy: the real job is never changed
    raw = session.get(RawPost, job.raw_post_id) if job.raw_post_id else None
    post = raw.text if raw else ""
    full_profile = agent.load_profile()
    with llm.track_tokens() as tracker:
        if post:
            reason = agent._apply_classification(probe, agent.classify_post(post))
            if reason:
                return {"job": job.id, "role": job.role, "rejected": reason, "tracker": tracker}
        profile = agent.profile_for(full_profile, probe, post)
        v1, writer = agent.write_email(probe, profile, post)
        review, reviewer = agent.review_email(v1, probe, profile, writer=writer)
        footer = agent.email_footer(full_profile, agent.relocation_cities(probe, post))
        agent._polish_review(review, probe, footer, name=full_profile.get("name"))
        problems = agent.code_checks(
            review.improved_subject, review.improved_body, full_profile, post, footer=footer
        )
        rounds = 1
        if problems:
            review, reviewer = agent.review_email(v1, probe, profile, problems, writer=writer)
            rounds = 2
    return {
        "job": job.id,
        "role": probe.role or job.role,
        "writer": writer,
        "reviewer": reviewer.split(":", 1)[1],
        "rounds": rounds,
        "score": review.score,
        "tracker": tracker,
    }


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    db.create_db_and_tables()
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    with db.new_session() as session:
        jobs = session.exec(
            select(Job).where(Job.status == JobStatus.drafted).order_by(Job.id).limit(limit)
        ).all()
        print(f"Measuring {len(jobs)} drafted job(s); nothing will be saved.\n")
        columns = f"{'job':>5}  {'role':<28} {'calls':>5} {'input':>7} {'output':>7} {'total':>7}"
        print(f"{columns}  writer -> reviewer")
        totals = []
        for job in jobs:
            try:
                r = measure_job(session, job)
            except llm.LLMError as exc:
                print(f"{job.id:>5}  stopped: {exc}")
                break
            finally:
                session.rollback()
            t = r["tracker"]
            prompt = sum(p for _, p, _ in t.calls)
            completion = sum(c for _, _, c in t.calls)
            models = (
                r.get("rejected")
                or f"{r['writer']} -> {r['reviewer']} (score {r['score']}, rounds {r['rounds']})"
            )
            print(
                f"{job.id:>5}  {(r['role'] or '?')[:28]:<28} {len(t.calls):>5} {prompt:>7} {completion:>7} "
                f"{t.total:>7}  {models}"
            )
            totals.append((prompt, completion, t.total, len(t.calls)))
        if totals:
            n = len(totals)
            print(
                f"\nAverage per email: {sum(x[2] for x in totals) / n:,.0f} tokens "
                f"(input {sum(x[0] for x in totals) / n:,.0f}, output {sum(x[1] for x in totals) / n:,.0f}, "
                f"{sum(x[3] for x in totals) / n:.1f} calls)"
            )


if __name__ == "__main__":
    main()
