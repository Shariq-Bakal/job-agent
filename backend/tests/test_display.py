"""The headed browser needs a screen: find it, fall back to Xvfb, or explain the problem."""

from unittest.mock import MagicMock

import pytest

from app import display, instahyre, scraper

# conftest replaces display.ensure_display in every test. This line runs at import time,
# before any fixture, so it keeps the real function.
ensure_display = display.ensure_display


@pytest.fixture
def x11(monkeypatch, tmp_path):
    """A fake /tmp/.X11-unix folder: touch X0, X1... to fake screens. Xvfb is not installed."""
    monkeypatch.setattr(display, "X11_DIR", tmp_path)
    monkeypatch.setattr(display, "_virtual", None)
    monkeypatch.setattr(display.shutil, "which", lambda name: None)
    monkeypatch.setattr(display, "default_xauthority", lambda: "/run/user/1000/gdm/Xauthority")
    return tmp_path


def test_a_working_display_is_left_alone(x11):
    (x11 / "X1").touch()
    env = {"DISPLAY": ":1", "XAUTHORITY": "/home/me/.Xauthority"}
    assert ensure_display(env) == "existing"
    assert env == {"DISPLAY": ":1", "XAUTHORITY": "/home/me/.Xauthority"}


def test_ssh_forwarded_display_is_trusted(x11):
    assert ensure_display({"DISPLAY": "localhost:10.0"}) == "existing"


def test_a_service_without_display_finds_the_desktop_screen(x11):
    (x11 / "X1").touch()
    (x11 / "X1024").touch()
    env = {}
    assert ensure_display(env) == "desktop"
    assert env == {"DISPLAY": ":1", "XAUTHORITY": "/run/user/1000/gdm/Xauthority"}


def test_a_stale_display_is_replaced(x11):
    (x11 / "X0").touch()
    env = {"DISPLAY": ":5", "XAUTHORITY": "/keep/me"}
    assert ensure_display(env) == "desktop"
    assert env == {"DISPLAY": ":0", "XAUTHORITY": "/keep/me"}  # an existing XAUTHORITY stays


def test_no_screen_uses_xvfb_when_installed(x11, monkeypatch):
    monkeypatch.setattr(display.shutil, "which", lambda name: "/usr/bin/Xvfb" if name == "Xvfb" else None)
    started = []

    def fake_popen(cmd, **kw):
        started.append(cmd)
        (x11 / "X99").touch()  # the virtual screen appears
        return MagicMock(poll=lambda: None)

    monkeypatch.setattr(display.subprocess, "Popen", fake_popen)
    env = {}
    assert ensure_display(env) == "virtual"
    assert env["DISPLAY"] == ":99"
    assert started[0][:2] == ["/usr/bin/Xvfb", ":99"]
    assert ensure_display({}) == "virtual" and len(started) == 1  # reused, not started twice


def test_xvfb_that_dies_is_not_used(x11, monkeypatch):
    monkeypatch.setattr(display.shutil, "which", lambda name: "/usr/bin/Xvfb")
    monkeypatch.setattr(display.subprocess, "Popen", lambda cmd, **kw: MagicMock(poll=lambda: 1))
    with pytest.raises(display.NoDisplayError):
        ensure_display({})


def test_no_screen_at_all_gives_the_plain_english_message(x11):
    with pytest.raises(display.NoDisplayError, match=r"no screen found\. Run scripts/service\.sh restart"):
        ensure_display({})


def test_scrape_without_a_screen_shows_the_message_and_alerts(monkeypatch, engine, notifications):
    def no_screen(env=None):
        raise display.NoDisplayError

    monkeypatch.setattr(display, "ensure_display", no_screen)
    monkeypatch.setattr(scraper, "_start_playwright", lambda: pytest.fail("browser must not start"))
    assert scraper.try_start(1)
    scraper.run_scrape(["react hiring"], sleep=lambda s: None)
    s = scraper.get_status()
    assert s["running"] is False
    assert s["error"] == display.NO_SCREEN_MSG  # shown on the Dashboard, not a stack trace
    assert notifications == [("LinkedIn scraping can't start", display.NO_SCREEN_MSG)]


def test_the_raw_x_server_error_is_translated():
    exc = Exception("Looks like you launched a headed browser without having a XServer running.")
    assert scraper._friendly_error(exc) == display.NO_SCREEN_MSG


def test_instahyre_browser_checks_the_screen_first(monkeypatch):
    def no_screen(env=None):
        raise display.NoDisplayError

    monkeypatch.setattr(display, "ensure_display", no_screen)
    with pytest.raises(display.NoDisplayError):
        instahyre.PlaywrightBrowser()
