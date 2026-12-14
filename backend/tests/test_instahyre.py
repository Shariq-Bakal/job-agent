"""The Instahyre "Interested" clicker, against SAVED sample pages (tests/data/instahyre) in a
fake browser: no real browser, no network, nothing is ever clicked on the real site."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import update

from app import instahyre
from app.models import AppState, Job, JobStatus

DATA = Path(__file__).parent / "data" / "instahyre"
JOB_URL = "https://www.instahyre.com/job-312345-react-developer-at-zeta-software-bangalore/"
JOB_URL_2 = "https://www.instahyre.com/job-312399-node-js-developer-at-beta-labs/"


def page(name: str) -> str:
    return (DATA / name).read_text()


def view(name: str, url: str = JOB_URL) -> instahyre.PageView:
    return instahyre.view_from_html(url, page(name))


class FakeBrowser:
    """Serves saved pages. pages: url -> (html before, html after the click, or None)."""

    def __init__(self, pages: dict[str, tuple[str, str | None]], redirect: dict[str, str] | None = None):
        self.pages = pages
        self.redirect = redirect or {}
        self.opened: list[str] = []
        self.clicked: list[str] = []
        self.screenshots: list[Path] = []
        self.closed = False
        self.current = ""

    def open(self, url):
        self.opened.append(url)
        self.current = url
        return instahyre.view_from_html(self.redirect.get(url, url), page(self.pages[url][0]))

    def click(self, label):
        self.clicked.append(label)
        return instahyre.view_from_html(self.current, page(self.pages[self.current][1]))

    def screenshot(self, path):
        self.screenshots.append(path)

    def close(self):
        self.closed = True


def at(hour: int, minute: int = 0) -> datetime:
    return datetime.combine(date.today(), datetime.min.time()).replace(hour=hour, minute=minute).astimezone()


@pytest.fixture
def clicker(engine, monkeypatch, tmp_path):
    """Switch ON, DRY-RUN off, 11:00 local time, screenshots in a temp folder."""
    monkeypatch.setattr(instahyre, "SCREENSHOT_DIR", tmp_path / "shots")
    instahyre.set_on(True)
    instahyre.set_dry_run(False)
    sleeps: list[float] = []

    def go(browser, trigger="schedule", now=None, **kw):
        when = now or at(11)
        return instahyre.run(
            trigger, open_browser=lambda: browser, sleep=sleeps.append, now=lambda: when, **kw
        )

    go.sleeps = sleeps
    return go


def instahyre_job(session, url=JOB_URL, score=90, **kw):
    job = Job(
        role=kw.pop("role", "React Developer"),
        company=kw.pop("company", "Zeta Software"),
        location="Bangalore",
        source=kw.pop("source", "alert:instahyre"),
        external_id=url,
        apply_url=url,
        status=kw.pop("status", JobStatus.apply_manually),
        **kw,
    )
    session.add(job)
    session.commit()
    # the scoring hook computes match_score on save: set the test's score with plain SQL
    session.execute(update(Job).where(Job.id == job.id).values(match_score=score))
    session.commit()
    session.refresh(job)
    return job


# ---------- reading saved pages ----------


def test_a_job_page_with_interested_is_ready_and_hidden_buttons_are_ignored():
    v = view("job_interested.html")
    assert "Interested" in v.buttons and "Not interested" in v.buttons
    assert "Applied" not in v.buttons  # inside an ng-hide block
    assert "window.__INITIAL__" not in v.text  # scripts are not page text
    assert instahyre.classify(v) == instahyre.Verdict("ready", "Interested")


def test_an_apply_now_link_button_is_ready():
    assert instahyre.classify(view("job_apply.html")) == instahyre.Verdict("ready", "Apply Now")


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("job_interested_after.html", "done"),
        ("job_apply_after.html", "done"),
        ("job_already_applied.html", "done"),
        ("job_closed.html", "closed"),
        ("captcha.html", "captcha"),
        ("unusual.html", "unusual"),
        ("job_two_buttons.html", "unexpected"),
        ("job_with_question.html", "unexpected"),
    ],
)
def test_classify_saved_pages(name, kind):
    assert instahyre.classify(view(name)).kind == kind


def test_login_page_and_leaving_instahyre_stop():
    assert instahyre.classify(view("login.html", "https://www.instahyre.com/login/")).kind == "login"
    assert instahyre.classify(view("login.html", JOB_URL)).kind == "login"  # a password box
    left = instahyre.classify(view("job_interested.html", "https://evil.example.com/job-1/"))
    assert left.kind == "unexpected" and "left Instahyre" in left.detail


def test_a_non_job_instahyre_page_is_never_clicked_on():
    v = view("profile_page.html", "https://www.instahyre.com/candidate/profile/")
    assert instahyre.classify(v).kind == "unexpected"
    # even an Interested button is not clicked outside a /job-... page
    v = view("job_interested.html", "https://www.instahyre.com/candidate/opportunities/")
    assert instahyre.classify(v) == instahyre.Verdict(
        "unexpected", "not a job page: /candidate/opportunities/"
    )


# ---------- which jobs ----------


def test_only_good_instahyre_jobs_are_eligible(session):
    good = instahyre_job(session)
    instahyre_job(session, "https://www.instahyre.com/job-2-low/", score=60)
    instahyre_job(session, "https://www.instahyre.com/job-3-rejected/", status=JobStatus.rejected)
    instahyre_job(session, "https://www.instahyre.com/job-4-naukri/", source="alert:naukri")
    instahyre_job(session, "https://tr.instahyre.com/click?x=1")  # not a job link
    instahyre_job(session, "https://www.instahyre.com/job-5-x/", tags="check carefully: no company name")
    instahyre_job(session, "https://www.instahyre.com/job-6-x/", role="Developer, registration fee Rs 500")
    best = instahyre_job(session, "https://www.instahyre.com/job-7-best/", score=100)
    assert [j.id for j in instahyre.eligible_jobs(session)] == [best.id, good.id]


# ---------- a real run ----------


def test_a_run_clicks_confirms_and_marks_applied(clicker, session):
    a = instahyre_job(session, JOB_URL, score=95)
    b = instahyre_job(session, JOB_URL_2, score=80)
    browser = FakeBrowser(
        {
            JOB_URL: ("job_interested.html", "job_interested_after.html"),
            JOB_URL_2: ("job_apply.html", "job_apply_after.html"),
        }
    )
    result = clicker(browser)
    assert result["clicks_today"] == 2 and "stopped" not in result
    assert browser.clicked == ["Interested", "Apply Now"] and browser.closed
    for job in (a, b):
        session.refresh(job)
        assert (job.status, job.applied_via) == (JobStatus.applied, "instahyre") and job.applied_at
    assert len(clicker.sleeps) == 1 and 120 <= clicker.sleeps[0] <= 300  # one 2-5 minute gap
    status = instahyre.get_status(session)
    assert status["clicks_today"] == 2 and status["ran_today"]
    assert status["log"][0]["action"] == "clicked 'Apply Now'"


def test_dry_run_only_logs_what_it_would_click(clicker, session):
    job = instahyre_job(session)
    instahyre.set_dry_run(True)
    browser = FakeBrowser({JOB_URL: ("job_interested.html", None)})
    result = clicker(browser)
    assert result["dry_run"] and result["would_click_today"] == 1
    assert browser.clicked == []  # nothing clicked
    session.refresh(job)
    assert job.status == JobStatus.apply_manually
    status = instahyre.get_status(session)
    assert status["clicks_today"] == 0 and status["would_click_today"] == 1
    assert status["log"][0]["action"] == "would click 'Interested'"


def test_dry_run_now_works_while_the_switch_is_off_but_a_real_run_does_not(clicker, session):
    instahyre_job(session)
    instahyre.set_on(False)
    browser = FakeBrowser({JOB_URL: ("job_interested.html", None)})
    assert clicker(browser, trigger="manual", dry=True)["would_click_today"] == 1
    assert "switched OFF" in clicker(FakeBrowser({}), trigger="schedule")["skipped"]
    assert "switched OFF" in clicker(FakeBrowser({}), trigger="manual", dry=False)["skipped"]


def test_already_applied_and_closed_jobs_are_not_clicked(clicker, session):
    done = instahyre_job(session, JOB_URL, score=95)
    closed = instahyre_job(session, JOB_URL_2, score=80)
    browser = FakeBrowser({JOB_URL: ("job_already_applied.html", None), JOB_URL_2: ("job_closed.html", None)})
    result = clicker(browser)
    assert browser.clicked == [] and result["clicks_today"] == 0
    session.refresh(done)
    session.refresh(closed)
    assert done.status == JobStatus.applied
    assert closed.status == JobStatus.skipped and closed.reject_reason.startswith("instahyre: no longer")


# ---------- stop rules ----------


@pytest.mark.parametrize(
    ("before", "after", "kind"),
    [
        ("captcha.html", None, "captcha"),
        ("login.html", None, "login"),
        ("unusual.html", None, "unusual"),
        ("job_two_buttons.html", None, "unexpected"),
        ("profile_page.html", None, "unexpected"),
        ("job_interested.html", "job_with_question.html", "unexpected"),  # a form popped up
        ("job_interested.html", "job_interested.html", "unexpected"),  # no confirmation
        ("job_interested.html", "captcha.html", "captcha"),
    ],
)
def test_stop_pause_7_days_and_warn(clicker, session, notifications, before, after, kind):
    instahyre_job(session, JOB_URL, score=95)
    instahyre_job(session, JOB_URL_2, score=80)
    browser = FakeBrowser({JOB_URL: (before, after), JOB_URL_2: ("job_apply.html", "job_apply_after.html")})
    result = clicker(browser)
    assert result["stopped"] == kind
    assert browser.opened == [JOB_URL]  # stopped at once: the next job is not opened
    assert len(browser.screenshots) == 1 and result["screenshot"] == str(browser.screenshots[0])
    until = datetime.fromisoformat(session.get(AppState, instahyre.PAUSED_UNTIL).value)
    assert timedelta(days=6, hours=23) < until - datetime.now(UTC) <= timedelta(days=7)
    assert notifications[-1][0] == "Instahyre clicker stopped and paused for 7 days"
    assert result["screenshot"] in notifications[-1][1]
    # paused: the next run does nothing, even the next day
    assert "paused until" in clicker(FakeBrowser({}), now=at(11) + timedelta(days=1))["skipped"]
    instahyre.resume()
    assert instahyre.pause_reason(session) is None


def test_the_pause_ends_by_itself_after_7_days(session):
    instahyre._set(session, instahyre.PAUSED, "captcha: x")
    instahyre._set(session, instahyre.PAUSED_UNTIL, (datetime.now(UTC) - timedelta(seconds=1)).isoformat())
    assert instahyre.pause_reason(session) is None


def test_a_click_is_refused_unless_exactly_one_button_matches(clicker, session, notifications):
    instahyre_job(session)

    class TwoButtons(FakeBrowser):
        def click(self, label):
            raise instahyre.ClickRefusedError("2 visible 'Interested' buttons, expected exactly 1")

    result = clicker(TwoButtons({JOB_URL: ("job_interested.html", None)}))
    assert result["stopped"] == "unexpected" and "expected exactly 1" in result["detail"]


def test_a_browser_crash_stops_the_run_without_a_pause(clicker, session, notifications):
    instahyre_job(session)

    class Crashing(FakeBrowser):
        def open(self, url):
            raise RuntimeError("Target page, context or browser has been closed")

    browser = Crashing({})
    assert "RuntimeError" in clicker(browser)["error"]
    assert browser.closed and instahyre.pause_reason(session) is None
    assert notifications[-1][0] == "Instahyre clicker run failed"


# ---------- limits ----------


def test_only_between_10_and_20(clicker, session):
    instahyre_job(session)
    assert "only between" in clicker(FakeBrowser({}), now=at(9, 59))["skipped"]
    assert "only between" in clicker(FakeBrowser({}), now=at(20))["skipped"]


def test_one_run_a_day(clicker, session):
    browser = FakeBrowser({})
    assert clicker(browser) == {"dry_run": False, "jobs": 0}  # nothing to do, but the run counts
    assert "already happened today" in clicker(browser)["skipped"]
    assert clicker(browser, now=at(11) + timedelta(days=1))["jobs"] == 0  # a new day


def test_never_more_than_10_clicks_a_day(clicker, session):
    pages = {}
    for i in range(12):
        url = f"https://www.instahyre.com/job-{900 + i}-react-developer/"
        instahyre_job(session, url, score=80 + i)
        pages[url] = ("job_interested.html", "job_interested_after.html")
    result = clicker(FakeBrowser(pages))
    assert result["clicks_today"] == 10 and result["jobs"] == 10
    assert len(clicker.sleeps) == 9
    assert all(120 <= s <= 300 for s in clicker.sleeps)


def test_the_run_stops_at_20_00(clicker, session):
    instahyre_job(session, JOB_URL, score=95)
    instahyre_job(session, JOB_URL_2, score=80)
    times = iter([at(19, 58), at(19, 58), at(20, 1)])
    browser = FakeBrowser({JOB_URL: ("job_interested.html", "job_interested_after.html")})
    result = instahyre.run(
        "schedule", open_browser=lambda: browser, sleep=lambda s: None, now=lambda: next(times)
    )
    assert browser.opened == [JOB_URL] and result["clicks_today"] == 1


def test_the_daily_time_is_random_between_10_and_19():
    import random

    rng = random.Random(1)
    times = [instahyre.pick_run_time(date(2026, 12, 14), rng) for _ in range(200)]
    assert all(at(10).time() <= t.time() <= at(19).time() for t in times)
    assert len({t.time() for t in times}) > 150


def test_plan_day_adds_one_job_and_replaces_the_old_one(monkeypatch):
    from apscheduler.schedulers.background import BackgroundScheduler

    scheduler = BackgroundScheduler()
    monkeypatch.setattr(instahyre, "_local_now", lambda: at(0, 10))
    first = instahyre.plan_day(scheduler)
    second = instahyre.plan_day(scheduler)
    assert first and second and len(scheduler.get_jobs()) == 1
    monkeypatch.setattr(instahyre, "_local_now", lambda: at(23))
    assert instahyre.plan_day(scheduler) is None and scheduler.get_jobs() == []
    assert instahyre.plan_day(None) is None


def test_the_automation_switch_does_not_touch_the_instahyre_job(monkeypatch):
    from apscheduler.schedulers.background import BackgroundScheduler

    from app import automation

    scheduler = BackgroundScheduler()
    scheduler.add_job(print, "interval", hours=1, id="instahyre-run")
    scheduler.add_job(print, "interval", hours=1, id="cycle")
    scheduler.start(paused=True)
    try:
        monkeypatch.setattr(automation, "scheduler", scheduler)
        automation._apply_switch(False)
        assert scheduler.get_job("cycle").next_run_time is None  # paused
        assert scheduler.get_job("instahyre-run").next_run_time is not None  # not paused
    finally:
        scheduler.shutdown(wait=False)


# ---------- the API ----------


def test_dashboard_api(client, session, monkeypatch):
    s = client.get("/instahyre").json()
    assert (s["enabled"], s["dry_run"], s["clicks_today"], s["max_per_day"]) == (False, True, 0, 10)
    assert client.post("/instahyre/enabled", json={"enabled": True}).json()["enabled"] is True
    assert client.post("/instahyre/dry-run", json={"enabled": False}).json()["dry_run"] is False
    started = []
    monkeypatch.setattr(instahyre, "start_dry_run_now", lambda: started.append(1))
    assert client.post("/instahyre/dry-run-now").status_code == 202 and started
    monkeypatch.setattr(instahyre, "start_dry_run_now", lambda: "only between 10:00 and 20:00")
    r = client.post("/instahyre/dry-run-now")
    assert r.status_code == 409 and r.json()["detail"] == "Only between 10:00 and 20:00"
    instahyre._set(session, instahyre.PAUSED, "login: x")
    instahyre._set(session, instahyre.PAUSED_UNTIL, (datetime.now(UTC) + timedelta(days=7)).isoformat())
    assert client.get("/instahyre").json()["paused"].startswith("paused until")
    assert client.post("/instahyre/resume").json()["paused"] is None


def test_start_dry_run_now_checks_the_rules_first(engine, monkeypatch):
    monkeypatch.setattr(instahyre, "_local_now", lambda: at(7))
    assert instahyre.start_dry_run_now() == "only between 10:00 and 20:00"
    ran = []
    monkeypatch.setattr(instahyre, "_local_now", lambda: at(11))
    monkeypatch.setattr(instahyre, "run", lambda *a, **kw: ran.append(kw))
    assert instahyre.start_dry_run_now() is None
    import time

    for _ in range(50):
        if ran:
            break
        time.sleep(0.01)
    assert ran == [{"dry": True}]


# ---------- the real-browser wrapper, with fake Playwright objects (no browser starts) ----------


class FakeLocator:
    def __init__(self, page, count=1):
        self.page, self._count, self.filters = page, count, []

    def filter(self, **kw):
        self.filters.append(kw)
        return self

    def count(self):
        return self._count

    def click(self):
        self.page.clicks += 1
        self.page.html = page("job_interested_after.html")


class FakePage:
    def __init__(self):
        self.url, self.html, self.clicks, self.matches = "", "", 0, 1
        self.frames = [type("F", (), {"url": "https://www.google.com/recaptcha/api2/anchor"})()]
        self.gone_to = []

    def goto(self, url, **kw):
        self.gone_to.append(url)
        self.url, self.html = url, page("job_interested.html")

    def content(self):
        return self.html

    def locator(self, selector):
        assert selector == instahyre.CLICKABLE_SELECTOR
        self.last = FakeLocator(self, self.matches)
        return self.last

    def screenshot(self, path, full_page):
        Path(path).write_bytes(b"png")


class FakeContext:
    def __init__(self):
        self.pages = [FakePage()]
        self.closed = False

    def set_default_timeout(self, ms):
        pass

    def wait_for_event(self, name, timeout):
        assert (name, timeout) == ("close", 0)

    def close(self):
        self.closed = True


@pytest.fixture
def fake_playwright(monkeypatch, tmp_path):
    import playwright.sync_api

    launched = {}
    context = FakeContext()

    class Chromium:
        def launch_persistent_context(self, **kw):
            launched.update(kw)
            return context

    class Runner:
        chromium = Chromium()
        stopped = False

        def start(self):
            return self

        def stop(self):
            Runner.stopped = True

    monkeypatch.setattr(playwright.sync_api, "sync_playwright", lambda: Runner())
    monkeypatch.setattr(instahyre, "SETTLE_SECONDS", 0)
    monkeypatch.setattr(instahyre.settings, "INSTAHYRE_PROFILE_DIR", str(tmp_path / "instahyre_profile"))
    return launched, context, Runner


def test_the_browser_uses_its_own_profile_and_hides_nothing(fake_playwright, tmp_path):
    launched, context, runner = fake_playwright
    browser = instahyre.PlaywrightBrowser()
    assert launched["user_data_dir"] == str(tmp_path / "instahyre_profile")
    assert launched["headless"] is False and launched["chromium_sandbox"] is True
    assert "args" not in launched and "user_agent" not in launched  # no stealth tricks
    v = browser.open(JOB_URL)
    assert instahyre.classify(v).kind == "captcha"  # the live frame list is read too
    browser.page.frames = []
    v = browser.open(JOB_URL)
    assert instahyre.classify(v) == instahyre.Verdict("ready", "Interested")
    after = browser.click("Interested")
    assert browser.page.clicks == 1 and instahyre.classify(after).kind == "done"
    assert {"visible": True} in browser.page.last.filters
    browser.page.matches = 2
    with pytest.raises(instahyre.ClickRefusedError):
        browser.click("Interested")
    assert browser.page.clicks == 1  # refused: nothing clicked
    browser.screenshot(tmp_path / "shot.png")
    assert (tmp_path / "shot.png").exists()
    browser.close()
    assert context.closed and runner.stopped


def test_login_opens_the_login_page_and_waits_for_you(fake_playwright):
    _, context, _ = fake_playwright
    instahyre.login()
    assert context.pages[0].gone_to == [instahyre.LOGIN_URL] and context.closed


def test_command_line(monkeypatch, engine):
    import sys

    calls = []
    monkeypatch.setattr(instahyre, "login", lambda: calls.append("login"))
    monkeypatch.setattr(instahyre, "run", lambda trigger, dry: calls.append((trigger, dry)) or {})
    monkeypatch.setattr(instahyre.db, "create_db_and_tables", lambda: None)
    for argv in (["--login"], ["--dry-run-now"], []):
        monkeypatch.setattr(sys, "argv", ["instahyre", *argv])
        instahyre.main()
    assert calls == ["login", ("manual", True)]


def test_input_buttons_and_broken_html_are_read_safely():
    v = instahyre.view_from_html(
        JOB_URL, '<div><input type="submit" value=" Apply "></span><p>text</p></div></b><button>  </button>'
    )
    assert v.buttons == ["Apply"] and v.text == "text"
