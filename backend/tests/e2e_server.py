"""A TEST backend for the Playwright browser tests (frontend/tests/e2e).

    python -m tests.e2e_server            (from backend/, port 8020)

Safe by construction:
  - a new database in a temp folder, filled with made-up sample jobs
  - DRY_RUN on, AUTO_SEND off, no scheduler, backend/.env NOT read (so no real keys)
  - a made-up profile and resume
  - no internet: any connection outside this machine raises an error
"""

import atexit
import json
import os
import shutil
import socket
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

PORT = int(os.environ.get("E2E_BACKEND_PORT", "8020"))
FRONTEND_PORT = int(os.environ.get("E2E_FRONTEND_PORT", "3020"))
TMP = Path(tempfile.mkdtemp(prefix="job-agent-e2e-"))
atexit.register(shutil.rmtree, TMP, ignore_errors=True)

os.environ.update(
    JOB_AGENT_ENV_FILE="",
    DATABASE_URL=f"sqlite:///{TMP / 'e2e.db'}",
    DRY_RUN="true",
    AUTO_SEND="false",
    RUN_SCHEDULER="false",
    TELEGRAM_BOT_TOKEN="",
    DESKTOP_NOTIFICATIONS="false",
    GMAIL_ADDRESS="",
    GMAIL_APP_PASSWORD="",
    GROQ_API_KEY="",
    PROFILE_PATH=str(TMP / "profile.json"),
    RESUME_PATH=str(TMP / "resume.pdf"),
)

_real_connect = socket.socket.connect


def _local_only(sock: socket.socket, address) -> None:
    host = address[0] if isinstance(address, tuple) else address
    if isinstance(host, str) and (host in ("localhost", "::1") or host.startswith(("127.", "/"))):
        return _real_connect(sock, address)
    raise ConnectionRefusedError(f"e2e server: no internet ({address})")


socket.socket.connect = _local_only

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.fakes import PROFILE  # noqa: E402

(TMP / "profile.json").write_text(json.dumps(PROFILE))
(TMP / "resume.pdf").write_bytes(b"%PDF-1.4 e2e")

from app import security  # noqa: E402

security.ALLOWED_ORIGINS += [f"http://localhost:{FRONTEND_PORT}", f"http://127.0.0.1:{FRONTEND_PORT}"]

import uvicorn  # noqa: E402
from sqlmodel import Session, SQLModel  # noqa: E402

from app import db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    Application,
    ApplicationStatus,
    AutomationRun,
    EmailDraft,
    Job,
    JobStatus,
    RawPost,
    Reply,
)

AI_PART = (
    "Hi Asha,\nI saw your LinkedIn post about the React Developer role at Acme.\n"
    "I have 2+ years of experience.\n- Built BlogCraft with 8 CRUD endpoints\n"
    "- Deployed BlogCraft with a React front end"
)


def seed() -> None:
    """One job in every state the pages show."""
    now = datetime.now(UTC)
    with Session(db.engine) as s:
        post = RawPost(
            author="Asha Rao",
            headline="Talent Partner at Acme",
            text="We are hiring a React Developer at Acme (1-3 years, Remote). Send your CV to hr@acme.com",
            post_url="https://www.linkedin.com/feed/update/urn:li:activity:1/",
            text_hash="e2e-1",
        )
        s.add(post)
        s.commit()

        def job(**kw) -> Job:
            j = Job(**kw)
            s.add(j)
            s.commit()
            return j

        drafted = job(
            email="hr@acme.com",
            email_domain="acme.com",
            author_name="Asha Rao",
            role="React Developer",
            company="Acme",
            status=JobStatus.drafted,
            raw_post_id=post.id,
            source="linkedin",
        )
        s.add(EmailDraft(job_id=drafted.id, version=1, subject="React Developer application", body=AI_PART))
        s.add(
            EmailDraft(
                job_id=drafted.id,
                version=2,
                subject="Application: React Developer",
                body=AI_PART,
                reviewer_score=8,
                reviewer_feedback="[]",
            )
        )
        job(
            email="jobs@beta.io",
            email_domain="beta.io",
            role="Node.js Developer",
            company="Beta",
            status=JobStatus.new,
            source="linkedin",
        )
        job(
            email="talent@gamma.in",
            email_domain="gamma.in",
            role="Full Stack Developer",
            company="Gamma",
            status=JobStatus.needs_review,
            reject_reason="score 6 (needs 8)",
            source="greenhouse",
        )
        job(
            email="careers@bluewave.ae",
            email_domain="bluewave.ae",
            role="Web Developer",
            company="Bluewave Technologies",
            location="Dubai, UAE",
            status=JobStatus.new,
            source="linkedin",
            country="UAE",
            gulf_tier=1,
            tags="family visa OK",
        )
        job(
            role="Frontend Developer",
            company="Kappa Labs",
            location="Bangalore",
            source="alert:instahyre",
            external_id="ih1",
            apply_url="https://www.instahyre.com/job-312345-frontend-developer-at-kappa-labs/",
            status=JobStatus.applied,
            applied_via="instahyre",
            applied_at=now - timedelta(hours=2),
        )
        sent = job(
            email="hr@delta.com",
            email_domain="delta.com",
            role="MERN Developer",
            company="Delta",
            status=JobStatus.interview,
            source="linkedin",
        )
        job(
            role="React Developer",
            company="Zeta Software",
            location="Remote - India",
            source="himalayas",
            external_id="h1",
            apply_url="https://himalayas.app/companies/zeta/jobs/react-developer",
            status=JobStatus.apply_manually,
            posted_at=now - timedelta(hours=3),
        )
        job(
            role="Frontend Engineer",
            company="Omega",
            location="Bengaluru, India",
            source="lever",
            external_id="o1",
            apply_url="https://jobs.lever.co/omega/1",
            status=JobStatus.apply_manually,
            posted_at=now - timedelta(days=9),
        )
        app_row = Application(
            job_id=sent.id,
            email=sent.email,
            subject="Application: MERN Developer",
            sent_at=now - timedelta(days=3),
            follow_up_on=now + timedelta(days=2),
            status=ApplicationStatus.interview,
            message_id="<e2e-1@gmail.com>",
            replied_at=now - timedelta(days=1),
        )
        s.add(app_row)
        s.commit()
        s.add(
            Reply(
                application_id=app_row.id,
                message_id="<r-e2e@delta.com>",
                from_email="hr@delta.com",
                subject="Re: Application: MERN Developer",
                body="Can we talk tomorrow at 11?",
                label="interview",
                draft_subject="Re: Application: MERN Developer",
                draft_body="Hi,\nThank you! 11 tomorrow works for me.\nTest Person",
                draft_problems="[]",
                draft_status="draft",
            )
        )
        s.add(
            AutomationRun(
                trigger="schedule",
                started_at=now - timedelta(hours=1),
                finished_at=now - timedelta(minutes=59),
                ok=True,
                results=json.dumps({"draft": {"drafted": 1}}),
            )
        )
        s.commit()


@app.post("/e2e/reset", include_in_schema=False)
def reset() -> dict:
    """Test-only (this file is never loaded by the real app): fresh sample data before each test."""
    SQLModel.metadata.drop_all(db.engine)
    db.create_db_and_tables()
    seed()
    return {"ok": True}


if __name__ == "__main__":
    db.create_db_and_tables()
    seed()
    print(f"e2e backend: {TMP} on http://127.0.0.1:{PORT}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
