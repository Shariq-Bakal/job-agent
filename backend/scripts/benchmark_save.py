"""Measure save_posts() on a COPY of data/perf.db: 200 scraped posts, half from
recruiters already in the database.     .venv/bin/python -m scripts.benchmark_save [label]"""

import json
import os
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path

PERF_DB = Path(__file__).resolve().parent.parent / "data" / "perf.db"
COPY = Path(tempfile.gettempdir()) / "perf_copy.db"
os.environ["DATABASE_URL"] = f"sqlite:///{COPY}"

from app import db, scraper  # noqa: E402
from app.timing import count_queries  # noqa: E402

RESULTS = Path(__file__).resolve().parent / "benchmark_results.json"


def fake_posts(run: int, n: int = 200) -> list[dict]:
    posts = []
    for i in range(n):
        email = f"hr{i + 1}@company{i}.com" if i % 2 else f"new{run}_{i}@startup{i}.io"
        posts.append(
            {
                "author": f"R{i}",
                "headline": "HR",
                "post_url": "",
                "text": f"Run {run} post {i}: we are hiring a React developer (1-3 years). Mail {email}",
            }
        )
    return posts


def fresh_copy() -> None:
    """Copy perf.db with SQLite's backup API. A plain file copy is NOT safe in WAL
    mode: recent changes live in perf.db-wal, and a stale -wal file next to the
    copy corrupts it."""
    for suffix in ("", "-wal", "-shm"):
        Path(f"{COPY}{suffix}").unlink(missing_ok=True)
    src, dst = sqlite3.connect(PERF_DB), sqlite3.connect(COPY)
    src.backup(dst)
    src.close()
    dst.close()


def main():
    label = sys.argv[1] if len(sys.argv) > 1 else "run"
    times, queries = [], []
    for run in range(5):
        db.engine.dispose()  # close connections to the previous copy
        fresh_copy()  # same starting point for every run
        posts = fake_posts(run)
        with db.new_session() as session, count_queries() as counter:
            start = time.perf_counter()
            counts = scraper.save_posts(session, posts)
            times.append((time.perf_counter() - start) * 1000)
        queries.append(counter["queries"])
    db.engine.dispose()
    for suffix in ("", "-wal", "-shm"):
        Path(f"{COPY}{suffix}").unlink(missing_ok=True)
    result = {
        "avg_ms": round(statistics.mean(times), 1),
        "median_ms": round(statistics.median(times), 1),
        "queries": max(queries),
        "counts": counts,
    }
    print(
        f"{label}: save_posts(200 posts) avg {result['avg_ms']} ms, median {result['median_ms']} ms, "
        f"{result['queries']} SQL statements, {counts}"
    )
    all_results = json.loads(RESULTS.read_text()) if RESULTS.exists() else {}
    all_results.setdefault("save_posts", {})[label] = result
    RESULTS.write_text(json.dumps(all_results, indent=2))


if __name__ == "__main__":
    main()
