"""Scraper tests. No real browser: Playwright's page is a fake object."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from sqlmodel import select

from app import db, scraper
from app.filters import text_hash
from app.models import AppState, Job, JobStatus, RawPost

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
    """A fake Playwright page: each EXTRACT_JS call returns the next batch.

    The scraper runs its JavaScript through page.wait_for_function (it has a timeout)."""
    page = MagicMock()
    page.url = url
    page.is_closed.return_value = False
    batches = iter(batches)

    def wait_for_function(expression, arg=None, timeout=None):
        handle = MagicMock()
        value = next(batches, []) if scraper.EXTRACT_JS.strip() in expression else 0
        handle.json_value.return_value = {"value": value}
        return handle

    page.wait_for_function.side_effect = wait_for_function
    return page


def extract_calls(page):
    return sum(scraper.EXTRACT_JS.strip() in c.args[0] for c in page.wait_for_function.call_args_list)


def test_scrape_search_collects_unique_posts_and_stops_when_idle():
    clock = FakeClock()
    page = fake_page([[GOOD], [GOOD, SEEKER], [SEEKER]])
    result = scraper.scrape_search(
        page, "react hiring", max_seconds=600, idle_seconds=30, sleep=clock.sleep, clock=clock
    )
    assert [p["author"] for p in result.posts] == ["Asha", "Bob"]
    assert result.stopped == "idle" and clock.t < 600  # nothing new for 30 s, not the max time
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
    low, high = scraper.SEARCH_PAUSE_SECONDS
    assert (low, high) == (90, 240)  # longer pauses: 1.5 to 4 minutes
    assert any(low <= x <= high for x in sleeps)  # waited between the 2 searches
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


# ---------- faster scraping: stop early, wait for posts, block heavy files, closed browser ----------


def post(text, age=""):
    return {"author": "", "headline": "", "post_url": "", "text": text, "age": age}


@pytest.mark.parametrize(
    ("text", "minutes"),
    [("9m •", 9), ("3h", 180), ("1d •", 1440), ("2w", 20160), ("1mo", 43200), ("Follow", None), ("", None)],
)
def test_parse_age(text, minutes):
    age = scraper.parse_age(text)
    assert (age.total_seconds() / 60 if age else None) == minutes


def test_posted_before_needs_the_margin():
    now = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    cutoff = now - timedelta(hours=2)  # the last run started 2 h ago
    assert scraper.posted_before("3h", cutoff, now)  # posted 3 h+ ago: before that run
    assert not scraper.posted_before("2h", cutoff, now)  # "2h" may be 2 h 59 min: not sure
    assert not scraper.posted_before("1h", cutoff, now)  # newer than the last run
    assert not scraper.posted_before("", cutoff, now)  # no age: never assume covered


def test_scrape_search_stops_after_three_covered_posts_in_a_row():
    clock = FakeClock()
    new = [post(f"brand new hiring post number {i} " * 3) for i in range(2)]
    old = [post(f"old post we already read, number {i} " * 3) for i in range(5)]
    page = fake_page([new + old[:2], old[2:], [post("never reached " * 10)]])
    seen = set(text["text"] for text in old)
    result = scraper.scrape_search(
        page, "x", 600, sleep=clock.sleep, clock=clock, is_covered=lambda ps: [p["text"] in seen for p in ps]
    )
    assert result.stopped == "covered"
    assert len(result.posts) == 7  # stopped before the third scroll's batch
    assert extract_calls(page) == 2


def test_a_new_post_between_old_ones_resets_the_count():
    clock = FakeClock()
    a, b, c, d = (post(f"post {n} " * 10) for n in "abcd")
    page = fake_page([[a, b, c, d]])  # a, b old; c new; d old: never 3 old in a row
    covered = {a["text"], b["text"], d["text"]}
    result = scraper.scrape_search(
        page,
        "x",
        600,
        sleep=clock.sleep,
        clock=clock,
        is_covered=lambda ps: [p["text"] in covered for p in ps],
    )
    assert result.stopped == "idle"


def test_coverage_check_uses_the_last_successful_run(session, engine, monkeypatch):
    monkeypatch.setattr(db, "engine", engine)
    assert scraper.coverage_check("react hiring") is None  # never ran: never stop early

    last_run = datetime.now(UTC) - timedelta(hours=2)
    session.add(AppState(key=scraper.LAST_OK_KEY + "react hiring", value=last_run.isoformat()))
    before, after = post("saved before the last run " * 5), post("saved after the last run " * 5)
    session.add(
        RawPost(
            text=before["text"], text_hash=text_hash(before["text"]), scraped_at=last_run - timedelta(hours=1)
        )
    )
    session.add(
        RawPost(
            text=after["text"], text_hash=text_hash(after["text"]), scraped_at=last_run + timedelta(minutes=5)
        )
    )
    session.commit()

    check = scraper.coverage_check("react hiring")
    unseen_old, unseen_new = post("never saved, 5 hours old " * 5, "5h"), post("never saved, new " * 5, "30m")
    # saved after the last run started (another search, same cycle): not proof it was covered
    assert check([before, after, unseen_old, unseen_new]) == [True, False, True, False]
    assert scraper.coverage_check("vue hiring") is None  # per search


def test_scrape_search_waits_for_posts_instead_of_a_fixed_pause():
    clock = FakeClock()
    sleeps = []
    page = fake_page([[GOOD]])
    scraper.scrape_search(page, "x", 600, sleep=lambda s: (sleeps.append(s), clock.sleep(s)), clock=clock)
    page.wait_for_selector.assert_called_once_with(scraper.POSTS_SELECTOR, timeout=scraper.PAGE_TIMEOUT_MS)
    assert all(4 <= s <= 10 for s in sleeps)  # only the human-like pauses between scrolls are left


def test_no_posts_within_30_seconds_is_a_timeout():
    page = fake_page([[GOOD]])
    page.wait_for_selector.side_effect = PlaywrightTimeoutError("no posts")
    with pytest.raises(PlaywrightTimeoutError):
        scraper.scrape_search(page, "x", 600, sleep=lambda s: None, clock=FakeClock())


def test_no_posts_because_logged_out_is_reported_as_logout():
    page = fake_page([], url="https://www.linkedin.com/checkpoint/challenge")
    page.wait_for_selector.side_effect = PlaywrightTimeoutError("no posts")
    with pytest.raises(scraper.LoggedOutError):
        scraper.scrape_search(page, "x", 600, sleep=lambda s: None, clock=FakeClock())


def test_every_call_into_the_page_has_a_timeout():
    clock = FakeClock()
    page = fake_page([[GOOD]])
    scraper.scrape_search(page, "x", 600, idle_seconds=1, sleep=clock.sleep, clock=clock)
    page.evaluate.assert_not_called()  # evaluate would wait forever on a frozen page
    assert all(
        0 < c.kwargs["timeout"] <= scraper.JS_TIMEOUT_MS for c in page.wait_for_function.call_args_list
    )


def test_run_js_returns_falsy_values_and_passes_the_argument():
    page = MagicMock()
    page.wait_for_function.return_value.json_value.return_value = {"value": 0}
    assert scraper._run_js(page, "(n) => n - n", 7, timeout_ms=500) == 0
    expression = page.wait_for_function.call_args.args[0]
    assert expression.startswith("(arg) => ({ value: (") and "(n) => n - n" in expression
    assert page.wait_for_function.call_args.kwargs == {"arg": 7, "timeout": 500}


def test_a_frozen_page_cannot_hold_a_search_longer_than_4_minutes():
    clock = FakeClock()
    page = fake_page([[post(f"post {i} " * 10)] for i in range(1000)])  # never idle

    def slow(expression, arg=None, timeout=None):
        clock.t += timeout / 1000  # every call hangs until its timeout...
        raise PlaywrightTimeoutError("Timeout exceeded")

    page.wait_for_function.side_effect = slow
    with pytest.raises(PlaywrightTimeoutError):
        scraper.scrape_search(page, "x", max_seconds=600, sleep=clock.sleep, clock=clock)
    assert clock.t <= scraper.MAX_SEARCH_SECONDS  # ...and the first one already ends the search


def test_search_budget_shrinks_the_last_timeout():
    clock = FakeClock()
    page = fake_page([[post(f"post {i} " * 10)] for i in range(1000)])
    timeouts = []
    real = page.wait_for_function.side_effect

    def record(expression, arg=None, timeout=None):
        timeouts.append(timeout)
        return real(expression, arg, timeout)

    page.wait_for_function.side_effect = record
    with pytest.raises(PlaywrightTimeoutError, match="longer than 4 minutes"):
        # the scroll time limit (10 min) is longer than the 4-minute budget
        scraper.scrape_search(page, "x", max_seconds=600, idle_seconds=600, sleep=clock.sleep, clock=clock)
    assert clock.t <= scraper.MAX_SEARCH_SECONDS + scraper.SCROLL_PAUSE_SECONDS[1]  # at most one last pause
    assert min(timeouts) < scraper.JS_TIMEOUT_MS  # near the end, a call gets only the time left


def test_run_scrape_remembers_each_search_it_read(monkeypatch, engine, session):
    page = fake_page([[GOOD]], url="https://www.linkedin.com/feed/")
    mock_playwright(monkeypatch, page)
    clock = FakeClock()
    monkeypatch.setattr(scraper, "_now", clock)
    assert scraper.try_start(1)
    scraper.run_scrape(["react hiring"], sleep=clock.sleep)
    assert session.get(AppState, scraper.LAST_OK_KEY + "react hiring") is not None


def test_author_and_links_are_saved(session):
    good = dict(GOOD, author="Asha Rao", author_url="https://www.linkedin.com/in/asha-rao/")
    good["post_url"] = "https://www.linkedin.com/feed/update/urn:li:activity:1/"
    bad = dict(SEEKER, author_url="javascript:alert(1)", post_url="https://evil.example/x")
    scraper.save_posts(session, [good, bad])
    rows = {r.author: r for r in session.exec(select(RawPost)).all()}
    assert rows["Asha Rao"].author_url == "https://www.linkedin.com/in/asha-rao/"
    assert rows["Asha Rao"].post_url == "https://www.linkedin.com/feed/update/urn:li:activity:1/"
    assert rows["Bob"].author_url is None and rows["Bob"].post_url is None  # only LinkedIn links


def timing_out_page(goto_results):
    page = fake_page([[GOOD]] * 20, url="https://www.linkedin.com/feed/")
    page.goto.side_effect = goto_results
    return page


def test_three_timeouts_stop_the_run_and_warn(monkeypatch, engine):
    timeout = PlaywrightTimeoutError("Timeout 30000ms exceeded")
    page = timing_out_page([None, timeout, timeout, None, timeout, None, None])  # login, a, b, c, d...
    context = mock_playwright(monkeypatch, page)
    context.new_page.return_value = page  # a fresh tab after each timeout
    sent = []
    monkeypatch.setattr(scraper.notify, "notify", lambda title, text: sent.append((title, text)))
    clock = FakeClock()
    monkeypatch.setattr(scraper, "_now", clock)
    assert scraper.try_start(6)
    scraper.run_scrape(["a", "b", "c", "d", "e", "f"], max_minutes=1, sleep=clock.sleep)
    s = scraper.get_status()
    assert s["searches_done"] == 1  # only "c" worked; "e" and "f" were never tried
    assert page.goto.call_count == 5
    assert "3 searches timed out" in s["error"] and s["running"] is False and not s["blocked"]
    assert sent and sent[0][0] == "LinkedIn scraping stopped"


def test_two_timeouts_go_on_with_a_fresh_tab(monkeypatch, engine):
    timeout = PlaywrightTimeoutError("Timeout 30000ms exceeded")
    page = timing_out_page([None, timeout])
    context = mock_playwright(monkeypatch, page)
    fresh = fake_page([[GOOD]], url="https://www.linkedin.com/search/")
    context.new_page.return_value = fresh
    monkeypatch.setattr(scraper.notify, "notify", lambda *a: pytest.fail("no warning for 1 timeout"))
    clock = FakeClock()
    monkeypatch.setattr(scraper, "_now", clock)
    assert scraper.try_start(2)
    scraper.run_scrape(["a", "b"], max_minutes=1, sleep=clock.sleep)
    page.close.assert_called_once()  # the possibly frozen tab is closed
    assert scraper.get_status()["jobs_created"] == 1  # "b" ran on the fresh tab


def test_closed_browser_stops_the_run_instead_of_failing_every_search(monkeypatch, engine):
    page = fake_page([], url="https://www.linkedin.com/feed/")
    context = mock_playwright(monkeypatch, page)
    page.goto.side_effect = [None, PlaywrightError("Target page, context or browser has been closed")]
    page.is_closed.return_value = True
    context.new_page.side_effect = PlaywrightError("Browser has been closed")
    sleeps = []
    assert scraper.try_start(3)
    scraper.run_scrape(["a", "b", "c"], sleep=sleeps.append)
    s = scraper.get_status()
    assert "browser window was closed" in s["error"] and s["running"] is False
    assert page.goto.call_count == 2  # the login check and search "a"; "b" and "c" never tried
    assert not any(20 <= x <= 60 for x in sleeps)  # no pointless waits between dead searches


def test_closed_tab_gets_a_new_tab_and_goes_on(monkeypatch, engine):
    page = fake_page([], url="https://www.linkedin.com/feed/")
    context = mock_playwright(monkeypatch, page)
    page.goto.side_effect = [None, PlaywrightError("Target page has been closed")]
    page.is_closed.return_value = True
    new_page = fake_page([[GOOD]], url="https://www.linkedin.com/search/")
    context.new_page.return_value = new_page
    clock = FakeClock()
    monkeypatch.setattr(scraper, "_now", clock)
    assert scraper.try_start(2)
    scraper.run_scrape(["a", "b"], max_minutes=1, sleep=clock.sleep)
    assert scraper.get_status()["jobs_created"] == 1  # search "b" ran on the new tab


# ---------- the real JavaScript, in a real (headless, offline) browser ----------

LAYOUT_2026 = """<html><body><div data-testid="lazy-column">
<div role="listitem"><a href="https://www.linkedin.com/in/asha-rao/?mini=1"><img></a>
  <a href="https://www.linkedin.com/in/asha-rao/?mini=1"><p>Asha Rao</p><p>• 3rd+</p></a><p>9m •</p>
  <p data-testid="expandable-text-box">We are hiring a React developer. Ping
    <a href="https://www.linkedin.com/in/someone-else/">Someone Else</a> or mail hr@acme.com</p></div>
<div role="listitem"><a href="https://www.linkedin.com/company/c11/"><span aria-hidden="true">C11</span></a>
  <span>3h •</span>
  <p data-testid="expandable-text-box">Another post about hiring JavaScript developers, mail jobs@c11.com</p>
</div></div></body></html>"""


@pytest.fixture
def browser_page():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(headless=True)
        except PlaywrightError:
            try:
                browser = pw.chromium.launch(headless=True, channel="chrome")
            except PlaywrightError:
                pytest.skip("no browser installed for Playwright")
        page = browser.new_page()
        yield page
        browser.close()


def test_page_javascript_reads_the_current_linkedin_layout(browser_page):
    browser_page.set_content(LAYOUT_2026)
    posts = scraper._run_js(browser_page, scraper.EXTRACT_JS)
    assert [(p["author"], p["author_url"], p["age"]) for p in posts] == [
        ("Asha Rao", "https://www.linkedin.com/in/asha-rao/", "9m •"),  # not "Someone Else" from the text
        ("C11", "https://www.linkedin.com/company/c11/", "3h •"),
    ]
    assert scraper._run_js(browser_page, scraper.EXPAND_JS) == 0
    scraper._run_js(browser_page, scraper.SCROLL_JS, scraper.SCROLL_PIXELS)


def test_run_js_gives_up_on_a_frozen_page(browser_page):
    browser_page.evaluate("setTimeout(() => { while (true) {} }, 20)")
    browser_page.wait_for_timeout(200)
    with pytest.raises(PlaywrightTimeoutError):
        scraper._run_js(browser_page, scraper.EXTRACT_JS, timeout_ms=1000)


def test_jobs_are_tagged_from_their_post_but_not_rejected(session):
    post = dict(GOOD, text=GOOD["text"] + " Stipend during the training period, 1-year bond.")
    scraper.save_posts(session, [post])
    [job] = session.exec(select(Job)).all()
    assert job.status == JobStatus.new and job.tags == "bond, stipend, training"


# ---------- LinkedIn safety ----------


def test_unusual_traffic_page_stops_the_search(monkeypatch):
    page = fake_page([[GOOD]])
    page.wait_for_selector.side_effect = PlaywrightTimeoutError("no posts")
    real = page.wait_for_function.side_effect

    def text(expression, arg=None, timeout=None):
        if scraper.PAGE_TEXT_JS in expression:
            handle = MagicMock()
            handle.json_value.return_value = {
                "value": "We've detected unusual search traffic from your account"
            }
            return handle
        return real(expression, arg, timeout)

    page.wait_for_function.side_effect = text
    with pytest.raises(scraper.UnusualTrafficError, match="unusual search traffic"):
        scraper.scrape_search(page, "x", 600, sleep=lambda s: None, clock=FakeClock())


def test_run_scrape_stops_on_unusual_traffic_and_reports_it(monkeypatch, engine):
    page = fake_page([[GOOD]], url="https://www.linkedin.com/feed/")
    mock_playwright(monkeypatch, page)

    def unusual(*args, **kwargs):
        raise scraper.UnusualTrafficError("LinkedIn says: 'unusual traffic'")

    monkeypatch.setattr(scraper, "scrape_search", unusual)
    assert scraper.try_start(4)
    scraper.run_scrape(["react hiring", "mern hiring"], sleep=lambda s: None)
    s = scraper.get_status()
    assert s["unusual_traffic"] is True and s["running"] is False and s["searches_done"] == 0


def test_chrome_runs_with_its_sandbox_on(monkeypatch):
    chromium = MagicMock()
    monkeypatch.setattr(scraper, "chrome_installed", lambda: True)
    for mode in ("chrome_profile", "chromium"):
        monkeypatch.setattr(scraper.settings, "BROWSER_MODE", mode)
        scraper.open_browser(SimpleNamespace(chromium=chromium))
        kwargs = chromium.launch_persistent_context.call_args.kwargs
        assert kwargs["chromium_sandbox"] is True  # Playwright would otherwise add --no-sandbox
        assert "--no-sandbox" not in kwargs.get("args", [])


def test_the_13_linkedin_searches_and_the_cap():
    from app.config import DEFAULT_SEARCHES, Settings

    assert Settings(SCRAPE_SEARCHES=DEFAULT_SEARCHES).all_searches == [
        "react hiring", "node.js hiring", "mern hiring", "full stack developer hiring",
        "frontend developer hiring", "django hiring", "javascript developer hiring",
        "python developer hiring", "vue hiring",
        "developer hiring dubai", "it support hiring dubai", "hiring riyadh it", "hiring doha it",
    ]  # fmt: skip
    many = Settings(SCRAPE_SEARCHES=",".join(f"s{i}" for i in range(15)))
    assert len(many.searches) == 10  # never more than 10, even if .env lists more


def test_a_long_search_list_is_rotated_10_at_a_time(session, monkeypatch):
    from app import automation

    monkeypatch.setattr(automation.settings, "SCRAPE_SEARCHES", ",".join(f"s{i}" for i in range(13)))
    first = automation.searches_this_run(session)
    second = automation.searches_this_run(session)
    assert first == [f"s{i}" for i in range(10)]
    assert second == ["s10", "s11", "s12"] + [f"s{i}" for i in range(7)]
    assert set(first + second) == {f"s{i}" for i in range(13)}  # all 13 in 2 runs
    monkeypatch.setattr(automation.settings, "SCRAPE_SEARCHES", "a,b")
    assert automation.searches_this_run(session) == ["a", "b"]  # a short list is not rotated


# ---------- --check-login (opens the feed, scrapes nothing) ----------


@pytest.mark.parametrize(
    ("url", "logged_in"),
    [
        ("https://www.linkedin.com/feed/", True),
        ("https://www.linkedin.com/login?session_redirect=feed", False),
        ("https://www.linkedin.com/", False),  # the guest homepage
    ],
)
def test_check_login_reports_and_always_closes_the_browser(monkeypatch, url, logged_in):
    page = fake_page([], url=url)
    context = mock_playwright(monkeypatch, page)
    assert scraper.check_login(sleep=lambda s: None) is logged_in
    page.goto.assert_called_once()
    assert scraper.EXTRACT_JS.strip() not in str(page.wait_for_function.call_args_list)  # no scraping
    context.close.assert_called_once()


@pytest.mark.parametrize(("logged_in", "code"), [(True, 0), (False, 1)])
def test_check_login_command_exit_code(monkeypatch, logged_in, code):
    monkeypatch.setattr(scraper, "check_login", lambda: logged_in)
    monkeypatch.setattr("sys.argv", ["scraper", "--check-login"])
    with pytest.raises(SystemExit) as exit_info:
        scraper.main()
    assert exit_info.value.code == code


def test_a_browser_error_is_a_friendly_message_not_a_traceback(monkeypatch):
    def broken():
        raise PlaywrightError("Executable doesn't exist at /ms-playwright/chromium")

    monkeypatch.setattr(scraper, "check_login", broken)
    monkeypatch.setattr("sys.argv", ["scraper", "--check-login"])
    with pytest.raises(SystemExit) as exit_info:
        scraper.main()
    assert str(exit_info.value.code).startswith("Error: ")
