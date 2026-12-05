"""Measure API speed on data/perf.db (run scripts.seed_perf first).

    .venv/bin/python -m scripts.benchmark [label]

Each endpoint: 2 warm-up calls, then 20 measured calls. Time is read from the
X-Process-Time-ms header (server time), queries from X-DB-Queries."""

import json
import os
import statistics
import sys
from pathlib import Path

PERF_DB = Path(__file__).resolve().parent.parent / "data" / "perf.db"
os.environ["DATABASE_URL"] = f"sqlite:///{PERF_DB}"
os.environ["DRY_RUN"] = "true"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import db  # noqa: E402
from app.main import app  # noqa: E402

RUNS, WARMUP = 20, 2
RESULTS = Path(__file__).resolve().parent / "benchmark_results.json"


def endpoints(client):
    drafted_ids = [
        r[0]
        for r in db.engine.connect().execute(
            text("SELECT id FROM job WHERE status='drafted' ORDER BY id LIMIT 20")
        )
    ]
    last_page = client.get("/jobs?limit=20").json()["total"] // 20
    return {
        "GET /jobs (page 1)": lambda i: "/jobs?page=1&limit=20",
        "GET /jobs?status=drafted": lambda i: "/jobs?status=drafted&page=1&limit=20",
        f"GET /jobs?page={last_page} (deep page)": lambda i: f"/jobs?page={last_page}&limit=20",
        "GET /jobs/{id}": lambda i: f"/jobs/{drafted_ids[i % len(drafted_ids)]}",
        "GET /stats": lambda i: "/stats",
        "GET /applications?due_followup=true": lambda i: "/applications?due_followup=true",
        "PATCH /jobs/{id} (a write)": lambda i: ("PATCH", f"/jobs/{drafted_ids[0]}", {"notes": f"note {i}"}),
    }


def measure(client, make_path):
    times, queries = [], set()
    for i in range(WARMUP + RUNS):
        path = make_path(i)
        if isinstance(path, tuple):  # ("PATCH", path, body): a write request
            r = client.request(path[0], path[1], json=path[2])
        else:
            r = client.get(path)
        assert r.status_code == 200, (path, r.text[:200])
        if i >= WARMUP:
            times.append(float(r.headers["X-Process-Time-ms"]))
            queries.add(int(r.headers["X-DB-Queries"]))
    return {
        "avg_ms": round(statistics.mean(times), 2),
        "median_ms": round(statistics.median(times), 2),
        "min_ms": round(min(times), 2),
        "queries": max(queries),
    }


def main():
    label = sys.argv[1] if len(sys.argv) > 1 else "run"
    if not PERF_DB.exists():
        sys.exit("Run first: .venv/bin/python -m scripts.seed_perf")
    db.create_db_and_tables()  # same startup step as the real app (adds any new indexes)
    client = TestClient(app, base_url="http://localhost", headers={"X-Job-Agent": "1"})
    results = {name: measure(client, path) for name, path in endpoints(client).items()}
    print(f"\n{label}  ({RUNS} runs each, server time)")
    print(f"{'endpoint':45} {'avg ms':>8} {'median':>8} {'min ms':>8} {'queries':>8}")
    for name, r in results.items():
        print(f"{name:45} {r['avg_ms']:8.2f} {r['median_ms']:8.2f} {r['min_ms']:8.2f} {r['queries']:8d}")
    all_results = json.loads(RESULTS.read_text()) if RESULTS.exists() else {}
    all_results[label] = results
    RESULTS.write_text(json.dumps(all_results, indent=2))


if __name__ == "__main__":
    main()
