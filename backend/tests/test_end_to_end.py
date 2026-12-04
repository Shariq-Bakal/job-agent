"""The whole journey of ONE job, through the real routes:

fake LinkedIn post -> scraper.save_posts (filters) -> Job "new"
-> POST /jobs/{id}/draft (both LLMs mocked) -> "drafted" with V1 + V2
-> POST /jobs/{id}/approve -> "approved"
-> POST /send/queue with DRY_RUN -> Application(dry_run) with follow_up_on = +6 days
"""
from datetime import timedelta

from sqlmodel import select

from app import agent, llm, mailer, scraper
from app.models import Job, JobStatus
from tests.fakes import CLASSIFY_OK, PROFILE, REVIEW_OK, WRITE_OK

POST = {
    "author": "Asha Rao", "headline": "Talent Partner at Acme",
    "post_url": "https://www.linkedin.com/feed/update/urn:li:activity:1/",
    "text": "We are hiring a React Developer at Acme (1-3 years, Remote). "
            "Send your CV to Careers@Acme.com",
}
SEEKER = {"author": "Bob", "headline": "", "post_url": "",
          "text": "#OpenToWork I'm looking for new opportunities as a React dev, mail bob@gmail.com"}


def test_one_job_from_post_to_application(client, session, monkeypatch, tmp_path):
    # --- safety settings for this test: DRY_RUN on, no delays, a fake PDF ---
    pdf = tmp_path / "resume.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")
    for key, value in dict(DRY_RUN=True, RESUME_PATH=str(pdf), MIN_DELAY_SECONDS=0,
                           MAX_DELAY_SECONDS=0, FOLLOW_UP_DAYS=6).items():
        monkeypatch.setattr(mailer.settings, key, value)

    # --- 1. scraper saves posts; filters decide ---
    counts = scraper.save_posts(session, [POST, SEEKER])
    assert counts["jobs_created"] == 1 and counts["rejected"] == 1
    job = session.exec(select(Job).where(Job.email == "careers@acme.com")).one()  # lowercased
    assert job.status == JobStatus.new and job.technology == "React" and job.min_years == 1

    # --- 2. AI pipeline, both models mocked (writer classifies + writes, reviewer reviews) ---
    answers = {"writer": [CLASSIFY_OK, WRITE_OK], "reviewer": [REVIEW_OK]}
    calls = []

    def fake_chat_json(provider, system, user, **kwargs):
        calls.append(provider)
        return answers[provider].pop(0)
    monkeypatch.setattr(llm, "chat_json", fake_chat_json)
    monkeypatch.setattr(llm, "model_name", lambda p: f"{p}-test")
    monkeypatch.setattr(agent, "load_profile", lambda: PROFILE)

    r = client.post(f"/jobs/{job.id}/draft")
    assert r.status_code == 200, r.text
    drafted = r.json()
    assert calls == ["writer", "writer", "reviewer"]
    assert drafted["job"]["status"] == "drafted" and drafted["job"]["company"] == "Acme"
    assert drafted["v2"]["reviewer_score"] == 8 and drafted["feedback"]["needs_edit"] is False

    # --- 3. human approves ---
    r = client.post(f"/jobs/{job.id}/approve")
    assert r.status_code == 200 and r.json()["status"] == "approved"

    # --- 4. send in DRY_RUN (TestClient runs the background task before returning) ---
    r = client.post("/send/queue")
    assert r.json() == {"started": True, "dry_run": True}
    send = client.get("/send/status").json()
    assert send["sent"] == 1 and send["stopped_reason"] is None and send["running"] is False

    # --- 5. the application is tracked with a follow-up date ---
    apps = client.get("/applications").json()["items"]
    assert len(apps) == 1
    application = apps[0]["application"]
    assert application["email"] == "careers@acme.com"
    assert application["status"] == "dry_run"
    assert application["subject"] == REVIEW_OK["improved_subject"]
    assert apps[0]["role"] == "React Developer" and apps[0]["company"] == "Acme"

    from datetime import datetime
    sent_at = datetime.fromisoformat(application["sent_at"])
    follow_up = datetime.fromisoformat(application["follow_up_on"])
    assert follow_up - sent_at == timedelta(days=6)

    # --- 6. dry run: the job stays approved, so it can be really sent later ---
    session.refresh(job)
    assert job.status == JobStatus.approved
    stats = client.get("/stats").json()
    assert stats["sent_today"] == 1 and stats["dry_run"] is True
