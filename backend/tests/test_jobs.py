import pytest

from app.models import Job, JobStatus


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is True and data["database"] is True
    assert data["dry_run"] is True and data["scheduler_running"] is False  # tests never start it
    assert data["models"] and {m["state"] for m in data["models"]} <= {"ok", "exhausted", "gone", "no key"}
    assert all(set(m) == {"spec", "roles", "state"} for m in data["models"])  # no keys, no reasons


def test_health_is_503_when_the_database_is_down(client, monkeypatch):
    monkeypatch.setattr("app.db.is_reachable", lambda: False)
    r = client.get("/health")
    assert r.status_code == 503
    assert r.json()["ok"] is False and r.json()["models"] == []


def test_create_job(client):
    r = client.post(
        "/jobs",
        json={
            "email": "Recruiter@Acme.com",
            "role": "Backend Engineer",
            "company": "Acme",
            "post_text": "We're hiring a Python backend engineer, 1-3 years.",
        },
    )
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["email"] == "recruiter@acme.com"  # lowercased
    assert job["email_domain"] == "acme.com"
    assert job["status"] == "new"
    assert job["raw_post_id"] is not None

    detail = client.get(f"/jobs/{job['id']}").json()
    assert detail["job"]["id"] == job["id"]
    assert detail["raw_post"]["text"].startswith("We're hiring")
    assert detail["drafts"] == []


def test_duplicate_email_returns_409(client):
    assert client.post("/jobs", json={"email": "hr@acme.com"}).status_code == 201
    r = client.post("/jobs", json={"email": "HR@acme.com"})  # same, different case
    assert r.status_code == 409
    assert "already exists" in r.json()["detail"]


def test_get_missing_job_returns_404(client):
    r = client.get("/jobs/9999")
    assert r.status_code == 404
    assert r.json()["detail"] == "Job 9999 not found"


def test_list_and_patch(client):
    first = client.post("/jobs", json={"email": "a@x.com"}).json()
    client.post("/jobs", json={"email": "b@y.com"})

    listing = client.get("/jobs").json()
    assert listing["total"] == 2
    assert listing["items"][0]["email"] == "b@y.com"  # newest first

    r = client.patch(f"/jobs/{first['id']}", json={"status": "rejected", "notes": "too senior"})
    assert r.status_code == 200
    assert r.json()["status"] == "rejected"

    rejected = client.get("/jobs?status=rejected").json()
    assert [j["email"] for j in rejected["items"]] == ["a@x.com"]

    assert client.patch("/jobs/9999", json={"status": "rejected"}).status_code == 404
    assert client.patch(f"/jobs/{first['id']}", json={"status": "bogus"}).status_code == 422


def test_timing_headers(client):
    client.post("/jobs", json={"email": "t@x.com"})
    r = client.get("/jobs")
    assert float(r.headers["X-Process-Time-ms"]) > 0
    assert r.headers["X-DB-Queries"] == "2"  # one COUNT + one page of rows


@pytest.mark.parametrize("status", ["approved", "sent", "drafted"])
def test_patch_cannot_skip_the_review_gate(client, status):
    job = client.post("/jobs", json={"email": "gate@x.com"}).json()
    r = client.patch(f"/jobs/{job['id']}", json={"status": status})
    assert r.status_code == 422  # only POST /jobs/{id}/approve and the sender set these


def test_text_fields_have_limits(client):
    assert client.post("/jobs", json={"email": "a@b.co", "role": "x" * 101}).status_code == 422
    job = client.post("/jobs", json={"email": "c@d.co"}).json()
    assert client.patch(f"/jobs/{job['id']}", json={"notes": "n" * 2001}).status_code == 422


def _website_job(session, ident, posted_days_ago=None, found_days_ago=0):
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    job = Job(
        source="lever",
        external_id=ident,
        role=f"Dev {ident}",
        status=JobStatus.apply_manually,
        posted_at=None if posted_days_ago is None else now - timedelta(days=posted_days_ago),
        created_at=now - timedelta(days=found_days_ago),
    )
    session.add(job)
    session.commit()
    return job


def test_apply_manually_newest_posted_first_and_days_filter(client, session):
    _website_job(session, "old", posted_days_ago=20)
    _website_job(session, "new", posted_days_ago=0.1, found_days_ago=3)
    _website_job(session, "mid", posted_days_ago=5)
    _website_job(session, "nodate", found_days_ago=1)  # unknown posted date: the found date counts

    def roles(days=None):
        url = "/jobs?status=apply_manually" + (f"&days={days}" if days else "")
        return [j["role"] for j in client.get(url).json()["items"]]

    assert roles() == ["Dev new", "Dev nodate", "Dev mid", "Dev old"]  # all, never deleted
    assert roles(14) == ["Dev new", "Dev nodate", "Dev mid"]
    assert roles(7) == ["Dev new", "Dev nodate", "Dev mid"]
    assert roles(1) == ["Dev new"]
    assert client.get("/stats").json()["apply_manually_recent"] == 3
