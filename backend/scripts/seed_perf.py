"""Fill a SEPARATE database (data/perf.db) with 50,000 fake jobs for performance tests.

.venv/bin/python -m scripts.seed_perf          # never touches data/job_agent.db
"""

import os
import random
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

PERF_DB = Path(__file__).resolve().parent.parent / "data" / "perf.db"
os.environ["DATABASE_URL"] = f"sqlite:///{PERF_DB}"  # must be set before importing app

from sqlmodel import Session, SQLModel, create_engine, insert  # noqa: E402

from app.models import Application, EmailDraft, Job, RawPost  # noqa: E402

N_JOBS = int(sys.argv[1]) if len(sys.argv) > 1 else 50_000
STATUSES = (
    ["new"] * 40
    + ["rejected"] * 30
    + ["drafted"] * 10
    + ["approved"] * 5
    + ["sent"] * 10
    + ["replied"] * 2
    + ["interview"] * 1
    + ["bounced"] * 2
)
TECHS = ["React", "Node.js", "MERN", "Django", "Python", "Full Stack", "Next.js"]
DOMAINS = ["gmail.com"] + [f"company{i}.com" for i in range(3000)]


def main():
    random.seed(42)
    PERF_DB.unlink(missing_ok=True)
    engine = create_engine(f"sqlite:///{PERF_DB}")
    SQLModel.metadata.create_all(engine)
    now = datetime.now(UTC)
    started = time.time()

    posts, jobs, drafts, apps = [], [], [], []
    for i in range(1, N_JOBS + 1):
        created = now - timedelta(minutes=random.randint(0, 90 * 24 * 60))
        status = random.choice(STATUSES)
        tech = random.choice(TECHS)
        email = f"hr{i}@{random.choice(DOMAINS)}"
        posts.append(
            dict(
                id=i,
                author=f"Recruiter {i}",
                headline="HR",
                post_url=None,
                text=f"We are hiring a {tech} developer (1-3 years). Mail {email}. " * 4,
                text_hash=f"{i:064x}",
                scraped_at=created,
            )
        )
        jobs.append(
            dict(
                id=i,
                raw_post_id=i,
                email=email,
                email_domain=email.split("@")[1],
                author_name=f"Recruiter {i}",
                role=f"{tech} Developer",
                company=f"Company {i % 3000}",
                technology=tech,
                min_years=random.randint(0, 3),
                location="Remote",
                status=status,
                reject_reason="reject word: senior" if status == "rejected" else None,
                notes=None,
                created_at=created,
            )
        )
        if status not in ("new", "rejected"):
            for v in (1, 2):
                drafts.append(
                    dict(
                        job_id=i,
                        version=v,
                        subject=f"{tech} Developer application",
                        body="Hi,\n" + "I build web apps. " * 20,
                        reviewer_score=8 if v == 2 else None,
                        reviewer_feedback='{"issues": [], "needs_edit": false}' if v == 2 else None,
                        model_used="qwen" if v == 1 else "grok",
                        created_at=created,
                    )
                )
        if status in ("sent", "replied", "interview", "bounced"):
            sent_at = created + timedelta(hours=random.randint(1, 48))
            apps.append(
                dict(
                    job_id=i,
                    email=email,
                    subject="application",
                    sent_at=sent_at,
                    follow_up_on=sent_at + timedelta(days=6),
                    status=status if status != "approved" else "sent",
                    notes=None,
                )
            )

    with Session(engine) as session:
        for model, rows in ((RawPost, posts), (Job, jobs), (EmailDraft, drafts), (Application, apps)):
            for chunk in range(0, len(rows), 5000):
                session.exec(insert(model), params=rows[chunk : chunk + 5000])
        session.commit()
    print(
        f"Seeded {PERF_DB.name}: {len(jobs)} jobs, {len(posts)} posts, {len(drafts)} drafts, "
        f"{len(apps)} applications in {time.time() - started:.1f}s"
    )


if __name__ == "__main__":
    main()
