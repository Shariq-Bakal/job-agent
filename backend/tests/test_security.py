"""The API can send real emails, so other websites must not be able to call it."""

from fastapi.testclient import TestClient

from app.main import app


def test_post_without_app_header_is_blocked(engine):
    bare = TestClient(app, base_url="http://localhost")
    r = bare.post("/send/queue")
    assert r.status_code == 403 and "X-Job-Agent" in r.json()["detail"]
    assert bare.post("/scrape").status_code == 403
    assert bare.get("/health").status_code == 200  # reading is fine


def test_foreign_origin_is_blocked(client):
    r = client.post("/send/stop", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.get("/stats", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_our_frontend_origin_is_allowed(client):
    r = client.post("/send/stop", headers={"Origin": "http://localhost:3000"})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_preflight_from_frontend_allows_app_header(client):
    r = client.options(
        "/jobs/1/approve",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-job-agent",
        },
    )
    assert r.status_code == 200


def test_wrong_host_is_rejected(engine):
    evil = TestClient(app, base_url="http://attacker.example", headers={"X-Job-Agent": "1"})
    assert evil.get("/health").status_code == 400
