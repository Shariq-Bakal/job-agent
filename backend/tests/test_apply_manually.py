"""The Apply manually page's backend: match score, sort by score, I applied / Skip / undo,
and the cover note."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import select

from app import agent, db
from app.models import Job, JobStatus
from app.scoring import match_score
from tests.fakes import PROFILE


def website_job(session, role, technology=None, min_years=None, location="Remote - India", days_ago=1, **kw):
    job = Job(
        role=role,
        company="Acme",
        technology=technology,
        min_years=min_years,
        location=location,
        external_id=role,
        apply_url="https://x/" + role,
        status=JobStatus.apply_manually,
        posted_at=datetime.now(UTC) - timedelta(days=days_ago),
        **{"source": "greenhouse", **kw},
    )
    session.add(job)
    session.commit()
    return job


@pytest.mark.parametrize(
    ("job", "score"),
    [
        (
            Job(role="React Developer", technology="React, Node.js, MongoDB", min_years=1, location="Remote"),
            100,
        ),
        (Job(role="Full Stack Engineer", technology="Python, Django", min_years=3, location="Bengaluru"), 60),
        (Job(role="Senior Java Engineer", technology="Java", min_years=8, location="Pune"), 0),
        (Job(), 20),  # nothing known: only "no years asked"
    ],
)
def test_match_score(job, score):
    assert match_score(job) == score


def test_the_score_is_saved_and_kept_fresh(session):
    job = website_job(session, "Java Engineer", technology="Java", min_years=8, location="Pune")
    assert job.match_score == 0
    job.role, job.technology = "React Developer", "React"  # e.g. corrected by hand
    session.add(job)
    session.commit()
    session.refresh(job)
    assert job.match_score == 40 + 10


def test_old_jobs_get_a_score_at_startup(session, engine):
    job = website_job(session, "React Developer", technology="React")
    with engine.begin() as conn:
        conn.exec_driver_sql("UPDATE job SET match_score = NULL")
    db.fill_match_scores()
    session.expire_all()
    assert session.get(Job, job.id).match_score == match_score(job)


def test_sort_by_best_match_then_newest(client, session):
    old_good = website_job(session, "React Developer", technology="React, Node.js", days_ago=5)
    new_weak = website_job(session, "Java Engineer", technology="Java", min_years=4, days_ago=0)
    new_good = website_job(session, "React Engineer", technology="React, Node.js", days_ago=1)
    ids = lambda r: [j["id"] for j in r.json()["items"]]  # noqa: E731
    newest = client.get("/jobs", params={"status": "apply_manually"})
    assert ids(newest) == [new_weak.id, new_good.id, old_good.id]
    best = client.get("/jobs", params={"status": "apply_manually", "sort": "score"})
    assert ids(best) == [new_good.id, old_good.id, new_weak.id]
    assert best.json()["items"][0]["match_score"] == 90
    assert client.get("/jobs", params={"sort": "random"}).status_code == 422


@pytest.mark.parametrize("button", ["applied", "skipped"])
def test_i_applied_and_skip_leave_the_list_and_can_be_undone(client, session, button):
    job = website_job(session, "React Developer")
    r = client.patch(f"/jobs/{job.id}", json={"status": button})
    assert r.status_code == 200 and r.json()["status"] == button
    assert client.get("/jobs", params={"status": "apply_manually"}).json()["total"] == 0
    assert client.get("/stats").json()["jobs_by_status"][button] == 1

    r = client.patch(f"/jobs/{job.id}", json={"status": "apply_manually"})  # Undo
    assert r.json()["status"] == "apply_manually"
    assert client.get("/jobs", params={"status": "apply_manually"}).json()["total"] == 1


def test_the_review_gate_still_cannot_be_skipped_by_hand(client, session):
    job = website_job(session, "React Developer")
    for status in ("approved", "sent", "drafted"):
        assert client.patch(f"/jobs/{job.id}", json={"status": status}).status_code == 422


def test_cover_note_from_the_profile(client, session, monkeypatch):
    monkeypatch.setattr(
        agent,
        "load_profile",
        lambda: dict(PROFILE, skills={"frontend": ["React.js", "Vue"], "backend": ["Node.js"]}),
    )
    job = website_job(session, "React Developer", technology="Node.js, React")
    note = client.get(f"/jobs/{job.id}/cover-note").json()["text"]
    assert note.startswith("Hi Acme team,\n\nI'm applying for the React Developer role at Acme.")
    assert "2+ years of experience with Node.js, React.js and Vue." in note  # the job's skills first
    assert "Recently I built BlogCraft: 8 CRUD endpoints." in note
    assert note.endswith("Thank you,\nTest Person\n+91 1234567890\ngithub.com/test\nlinkedin.com/in/test")
    assert client.get("/jobs/999/cover-note").status_code == 404


def test_cover_note_without_a_profile_is_a_clear_error(client, session, monkeypatch):
    def missing():
        raise agent.ProfileError("Profile not found")

    monkeypatch.setattr(agent, "load_profile", missing)
    job = website_job(session, "React Developer")
    r = client.get(f"/jobs/{job.id}/cover-note")
    assert r.status_code == 503 and r.json()["detail"] == "Profile not found"


def test_every_status_is_counted(client, session):
    assert set(client.get("/stats").json()["jobs_by_status"]) == {s.value for s in JobStatus}
    assert session.exec(select(Job)).all() == []


def test_filter_by_source_or_source_family(client, session):
    for source in ("greenhouse", "lever", "himalayas", "alert:naukri", "alert:wellfound"):
        website_job(session, f"React Developer {source}", source=source)
    ids = lambda source: sorted(  # noqa: E731
        j["source"]
        for j in client.get("/jobs", params={"status": "apply_manually", "source": source}).json()["items"]
    )
    assert ids("greenhouse,lever") == ["greenhouse", "lever"]
    assert ids("alert:") == ["alert:naukri", "alert:wellfound"]
    assert ids("himalayas") == ["himalayas"]
