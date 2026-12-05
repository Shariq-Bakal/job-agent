"""Time the three slowest parts on a temporary COPY of the real database.

    .venv/bin/python -m scripts.measure_hotspots <label>

1. filters: evaluate_post() on every saved LinkedIn post
2. dashboard: the API calls the Dashboard page makes
3. recheck: recheck_jobs rules-only passes (unsent jobs, then rejected jobs)
Results are added to scripts/hotspot_results.json under <label>.
"""

import json
import os
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
REAL_DB = BACKEND / "job_agent.db"
WORK = Path(tempfile.mkdtemp(prefix="hotspots_"))
COPY = WORK / "copy.db"
os.environ.update(DATABASE_URL=f"sqlite:///{COPY}", DRY_RUN="true", RUN_SCHEDULER="false", AUTO_SEND="false")

RESULTS = Path(__file__).resolve().parent / "hotspot_results.json"
DASHBOARD_CALLS = ["/stats", "/usage", "/automation", "/drafts/recent?limit=10", "/jobs?page=1&limit=20"]


def fresh_copy() -> None:
    """Copy the real database with SQLite's backup API (safe while the app is running)."""
    COPY.unlink(missing_ok=True)
    source, target = sqlite3.connect(REAL_DB), sqlite3.connect(COPY)
    with target:
        source.backup(target)
    source.close()
    target.close()


def best_of(runs: int, func) -> dict:
    times = []
    for _ in range(runs):
        start = time.perf_counter()
        func()
        times.append((time.perf_counter() - start) * 1000)
    return {"median_ms": round(statistics.median(times), 2), "min_ms": round(min(times), 2)}


def measure_filters() -> dict:
    from sqlmodel import select

    from app import db
    from app.config import settings
    from app.filters import evaluate_post
    from app.models import RawPost

    with db.new_session() as session:
        posts = [(p.text, f"{p.author or ''} {p.headline or ''}") for p in session.exec(select(RawPost))]

    def run() -> None:
        for text, extra in posts:
            evaluate_post(text, settings, extra_text=extra)

    return {"posts": len(posts), **best_of(5, run)}


def measure_dashboard() -> dict:
    from fastapi.testclient import TestClient

    from app.main import app

    out = {}
    with TestClient(app, base_url="http://localhost") as client:
        for path in DASHBOARD_CALLS:
            times, queries = [], set()
            for i in range(22):
                response = client.get(path)
                assert response.status_code == 200, (path, response.text[:200])
                if i >= 2:  # two warm-up calls
                    times.append(float(response.headers["X-Process-Time-ms"]))
                    queries.add(int(response.headers["X-DB-Queries"]))
            out[path] = {"median_ms": round(statistics.median(times), 2), "queries": max(queries)}
    out["total_median_ms"] = round(sum(v["median_ms"] for v in out.values()), 2)
    return out


def measure_recheck() -> dict:
    from scripts import recheck_jobs

    def unsent() -> None:
        fresh_copy()
        recheck_jobs.recheck(use_ai=False)

    def rejected() -> None:
        fresh_copy()
        recheck_jobs.recheck_rejected()

    copy_only = best_of(3, fresh_copy)["median_ms"]
    out = {"unsent (rules only)": best_of(3, unsent), "rejected (rules only)": best_of(3, rejected)}
    for value in out.values():  # report the recheck time without the copy time
        value["median_ms"] = round(value["median_ms"] - copy_only, 2)
        value["min_ms"] = round(value["min_ms"] - copy_only, 2)
    return out


def main() -> None:
    label = sys.argv[1] if len(sys.argv) > 1 else "run"
    fresh_copy()
    from app import db

    db.create_db_and_tables()
    results = {"filters": measure_filters(), "dashboard": measure_dashboard(), "recheck": measure_recheck()}
    print(json.dumps({label: results}, indent=2))
    saved = json.loads(RESULTS.read_text()) if RESULTS.exists() else {}
    saved[label] = results
    RESULTS.write_text(json.dumps(saved, indent=2) + "\n")
    shutil.rmtree(WORK, ignore_errors=True)


if __name__ == "__main__":
    main()
