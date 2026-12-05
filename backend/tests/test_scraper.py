"""Scraper tests. No real browser: Playwright's page is a fake object."""

from unittest.mock import MagicMock

import pytest
from sqlmodel import select

from app import scraper
from app.models import Job, JobStatus, RawPost

GOOD = {
    "author": "Asha",
    "headline": "HR at Acme",
    "post_url": "https://linkedin.com/x",
    "text": "We are hiring a React developer (1-3 years). Send your CV to HR@Acme.com",
}
SEEKER = {
    "author": "Bob",
    "headline": "",
    "post_url": "",
    "text": "I'm looking for new opportunities as a MERN developer, mail bob@gmail.com",
}
NO_EMAIL = {
    "author": "Cy",
    "headline": "",
    "post_url": "",
    "text": "We are hiring React developers, DM me for details please thanks",
}


# ---------- save_posts ----------


def test_save_posts_creates_new_and_rejected_jobs(session):
    counts = scraper.save_posts(session, [GOOD, SEEKER, NO_EMAIL])
    assert counts == {"posts_found": 3, "jobs_created": 1, "rejected": 2, "duplicates": 0}

    jobs = {j.email: j for j in session.exec(select(Job)).all()}
    assert jobs["hr@acme.com"].status == JobStatus.new
    assert jobs["hr@acme.com"].technology == "React"
    assert jobs["hr@acme.com"].author_name == "Asha"
    assert jobs["bob@gmail.com"].status == JobStatus.rejected
    assert jobs["bob@gmail.com"].reject_reason == "job seeker post"
    assert len(session.exec(select(RawPost)).all()) == 3  # the no-email post is still stored


def test_same_post_twice_is_a_duplicate(session):
    scraper.save_posts(session, [GOOD])
    counts = scraper.save_posts(session, [dict(GOOD, text=GOOD["text"].upper())])
    assert counts["duplicates"] == 1 and counts["posts_found"] == 0


def test_same_email_in_another_post_does_not_create_a_second_job(session):
    scraper.save_posts(session, [GOOD])
    other = dict(GOOD, text="Hiring Node.js devs too! 0-2 years. Apply at hr@acme.com today")
    counts = scraper.save_posts(session, [other])
    assert counts == {"posts_found": 1, "jobs_created": 0, "rejected": 0, "duplicates": 1}
    assert len(session.exec(select(Job)).all()) == 1


def test_rejected_job_is_reopened_by_a_better_post(session):
    senior = dict(GOOD, text="Hiring Senior React developer, mail hr@acme.com now please")
    scraper.save_posts(session, [senior])
    scraper.save_posts(session, [GOOD])
    job = session.exec(select(Job)).one()
    assert job.status == JobStatus.new and job.reject_reason is None


def test_ten_in_headline_is_rejected(session):
    scraper.save_posts(session, [dict(GOOD, headline="Community at TEN")])
    assert session.exec(select(Job)).one().reject_reason == "TEN post"


# ---------- helpers ----------


def test_search_url_has_24h_and_newest_first():
    url = scraper.build_search_url("react hiring")
    assert "keywords=react%20hiring" in url
    assert "past-24h" in url and "date_posted" in url


@pytest.mark.parametrize(
    "url, out",
    [
        ("https://www.linkedin.com/login?x", True),
        ("https://www.linkedin.com/checkpoint/challenge", True),
        ("https://www.linkedin.com/authwall", True),
        ("https://www.linkedin.com/feed/", False),
        ("https://www.linkedin.com/", True),  # guest homepage
        ("https://www.linkedin.com/search/results/content/?keywords=x", False),
    ],
)
def test_is_logged_out(url, out):
    assert scraper.is_logged_out(url) is out


# ---------- scrape_search with a fake page ----------


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


def fake_page(batches, url="https://www.linkedin.com/search/results/content/"):
    """A fake Playwright page: each EXTRACT_JS call returns the next batch."""
    page = MagicMock()
    page.url = url
    batches = iter(batches)

    def evaluate(js, *args):
        if js == scraper.EXTRACT_JS:
            return next(batches, [])
        return 0

    page.evaluate.side_effect = evaluate
    return page


def test_scrape_search_collects_unique_posts_and_stops_when_idle():
    clock = FakeClock()
    page = fake_page([[GOOD], [GOOD, SEEKER], [SEEKER]])
    posts = scraper.scrape_search(
        page, "react hiring", max_seconds=600, idle_seconds=30, sleep=clock.sleep, clock=clock
    )
    assert [p["author"] for p in posts] == ["Asha", "Bob"]
    assert clock.t < 600  # stopped because nothing new for 30 s, not by the max time
    page.goto.assert_called_once()


def test_scrape_search_stops_on_logout():
    clock = FakeClock()
    page = fake_page([[GOOD]], url="https://www.linkedin.com/checkpoint/challenge")
    with pytest.raises(scraper.LoggedOutError):
        scraper.scrape_search(page, "x", 60, sleep=clock.sleep, clock=clock)


# ---------- run_scrape + routes, with Playwright mocked ----------


def mock_playwright(monkeypatch, page):
    context = MagicMock(pages=[page])
    pw = MagicMock()
    pw.__enter__.return_value = pw
    monkeypatch.setattr(scraper, "_start_playwright", lambda: pw)
    monkeypatch.setattr(scraper, "open_browser", lambda _pw: context)
    return context


def test_run_scrape_saves_jobs_and_updates_status(monkeypatch, engine):
    page = fake_page([[GOOD, SEEKER]], url="https://www.linkedin.com/feed/")
    context = mock_playwright(monkeypatch, page)
    clock = FakeClock()
    monkeypatch.setattr(scraper, "_now", clock)
    sleeps = []

    def fake_sleep(seconds):
        sleeps.append(seconds)
        clock.sleep(seconds)

    assert scraper.try_start(2)
    scraper.run_scrape(["react hiring", "node hiring"], max_minutes=2, sleep=fake_sleep)

    s = scraper.get_status()
    assert s["running"] is False and s["error"] is None
    assert s["searches_done"] == 2 and s["jobs_created"] == 1 and s["rejected"] == 1
    assert any(20 <= x <= 60 for x in sleeps)  # waited between the 2 searches
    context.close.assert_called_once()


def test_run_scrape_reports_logout(monkeypatch, engine):
    page = fake_page([], url="https://www.linkedin.com/login")
    mock_playwright(monkeypatch, page)
    assert scraper.try_start(1)
    scraper.run_scrape(["react hiring"], sleep=lambda s: None)
    s = scraper.get_status()
    assert s["running"] is False
    assert "Not logged in" in s["error"]


def test_scrape_route_starts_and_409_when_running(client, monkeypatch):
    calls = []
    monkeypatch.setattr(scraper, "run_scrape", lambda *a: calls.append(a))
    r = client.post("/scrape", json={"searches": ["react hiring"]})
    assert r.status_code == 202 and r.json()["started"] is True
    assert calls == [(["react hiring"], None)]
    # The fake run_scrape never finished, so status.running is still True:
    assert client.post("/scrape").status_code == 409
    assert client.get("/scrape/status").json()["running"] is True
    scraper.status.running = False


def test_same_post_and_same_email_twice_in_one_batch(session):
    other = dict(GOOD, text="Also hiring Node.js devs, 1-2 years. Send your CV to hr@acme.com")
    counts = scraper.save_posts(session, [GOOD, dict(GOOD), other])
    assert counts == {"posts_found": 2, "jobs_created": 1, "rejected": 0, "duplicates": 2}
    assert len(session.exec(select(Job)).all()) == 1


def test_save_posts_lookups_do_not_grow_with_batch_size(session, engine):
    """No N+1: the number of SELECTs is the same for 5 or 50 posts.
    (INSERTs are one per new row, which is expected.)"""
    from sqlalchemy import event

    selects = []

    def record(conn, cursor, statement, *args):
        if statement.lstrip().upper().startswith("SELECT"):
            selects.append(statement)

    event.listen(engine, "before_cursor_execute", record)

    def posts(n, tag):
        return [
            dict(GOOD, text=f"{tag} {i}: we are hiring React devs 1-2 years, mail hr{tag}{i}@x{i}.com")
            for i in range(n)
        ]

    scraper.save_posts(session, posts(5, "a"))
    small = len(selects)
    selects.clear()
    scraper.save_posts(session, posts(50, "b"))
    event.remove(engine, "before_cursor_execute", record)
    assert len(selects) == small == 3  # hashes, old-script emails, existing jobs


# ---------- browser modes + --check-login (Playwright mocked) ----------


def fake_pw():
    pw = MagicMock()
    pw.__enter__.return_value = pw
    return pw


def test_chrome_profile_mode_uses_installed_chrome_with_old_args(monkeypatch, tmp_path):
    monkeypatch.setattr(scraper.settings, "BROWSER_MODE", "chrome_profile")
    monkeypatch.setattr(scraper.settings, "CHROME_PROFILE_DIR", str(tmp_path / "chrome_profile"))
    monkeypatch.setattr(scraper, "chrome_installed", lambda: True)
    pw = fake_pw()
    scraper.open_browser(pw)
    kwargs = pw.chromium.launch_persistent_context.call_args.kwargs
    assert kwargs["channel"] == "chrome"
    assert kwargs["user_data_dir"] == str(tmp_path / "chrome_profile")
    assert kwargs["args"] == scraper.OLD_LAUNCH_ARGS
    assert "--no-sandbox" not in kwargs["args"]
    assert not any("AutomationControlled" in a for a in kwargs["args"])
    assert not any("IsolateOrigins" in a or "site-per-process" in a for a in kwargs["args"])
    assert kwargs["viewport"] == {"width": 1366, "height": 768}
    assert kwargs["headless"] is False


def test_chrome_profile_never_points_at_the_old_project(monkeypatch):
    monkeypatch.setattr(scraper.settings, "BROWSER_MODE", "chrome_profile")
    assert "linkedinmails" not in str(scraper.settings.browser_profile_dir)
    assert str(scraper.settings.browser_profile_dir).endswith("data/chrome_profile")


def test_chromium_mode_keeps_playwright_chromium(monkeypatch, tmp_path):
    monkeypatch.setattr(scraper.settings, "BROWSER_MODE", "chromium")
    monkeypatch.setattr(scraper.settings, "BROWSER_PROFILE_DIR", str(tmp_path / "bp"))
    pw = fake_pw()
    scraper.open_browser(pw)
    kwargs = pw.chromium.launch_persistent_context.call_args.kwargs
    assert "channel" not in kwargs
    assert kwargs["user_data_dir"] == str(tmp_path / "bp")


def test_missing_chrome_gives_clear_error(monkeypatch):
    monkeypatch.setattr(scraper.settings, "BROWSER_MODE", "chrome_profile")
    monkeypatch.setattr(scraper, "chrome_installed", lambda: False)
    pw = fake_pw()
    with pytest.raises(scraper.ScraperSetupError, match="BROWSER_MODE=chromium"):
        scraper.open_browser(pw)
    pw.chromium.launch_persistent_context.assert_not_called()


def test_playwright_chrome_not_found_error_is_translated():
    exc = Exception("Chromium distribution 'chrome' is not found at /opt/google/chrome/chrome")
    assert "BROWSER_MODE=chromium" in scraper._friendly_error(exc)


@pytest.mark.parametrize(
    "url, expected, text",
    [
        ("https://www.linkedin.com/feed/", True, "Logged in"),
        ("https://www.linkedin.com/uas/login?session_redirect=feed", False, "Not logged in"),
    ],
)
def test_check_login_reports_and_scrapes_nothing(monkeypatch, caplog, url, expected, text):
    page = MagicMock(url=url)
    context = mock_playwright(monkeypatch, page)
    with caplog.at_level("INFO", logger="app.scraper"):
        assert scraper.check_login(sleep=lambda s: None) is expected
    assert text in caplog.text
    page.goto.assert_called_once_with(scraper.LINKEDIN_FEED, wait_until="domcontentloaded", timeout=30000)
    page.evaluate.assert_not_called()  # no scrolling / extracting
    context.close.assert_called_once()
