"""Print SQLite's query plan for the main queries (on data/perf.db).

    .venv/bin/python -m scripts.explain
"SCAN" = reads the whole table; "USE TEMP B-TREE" = sorts in memory; "SEARCH ... USING INDEX" = fast."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

PERF_DB = Path(__file__).resolve().parent.parent / "data" / "perf.db"
NOW = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")

WAITING = "status IN ('sent','dry_run')"
QUERIES = {
    "jobs list": "SELECT * FROM job ORDER BY created_at DESC, id DESC LIMIT 20 OFFSET 0",
    "jobs count": "SELECT count(*) FROM job",
    "jobs list by status": (
        "SELECT * FROM job WHERE status='drafted' ORDER BY created_at DESC, id DESC LIMIT 20"
    ),
    "jobs count by status": "SELECT count(*) FROM job WHERE status='drafted'",
    "drafts of a job": "SELECT * FROM emaildraft WHERE job_id=5 ORDER BY version",
    "stats group by": "SELECT status, count(*) FROM job GROUP BY status",
    "followups count": f"SELECT count(*) FROM application WHERE {WAITING} AND follow_up_on <= '{NOW}'",
    "followups list": (
        "SELECT application.*, job.role, job.company FROM application "
        "JOIN job ON job.id = application.job_id "
        f"WHERE application.{WAITING} AND application.follow_up_on <= '{NOW}' "
        "ORDER BY application.sent_at DESC, application.id DESC LIMIT 20"
    ),
    "sent today": f"SELECT count(*) FROM application WHERE sent_at >= '{NOW[:10]}' AND {WAITING}",
}

if __name__ == "__main__":
    con = sqlite3.connect(PERF_DB)
    for name, sql in QUERIES.items():
        plan = [row[3] for row in con.execute("EXPLAIN QUERY PLAN " + sql)]
        print(f"{name:22} {' | '.join(plan)}")
