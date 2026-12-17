"""Make sure the visible (headed) browser has a screen to open on.

A systemd service doesn't get the desktop's DISPLAY. scripts/service.sh imports it at every
start; if it is still missing, this module finds the desktop's X screen by itself, then tries
a virtual screen (Xvfb), and only then gives up with a message the Dashboard can show.
The browser stays headed in every case: only the screen it draws on changes.
"""

import logging
import os
import shutil
import subprocess
import time
from collections.abc import MutableMapping
from pathlib import Path

log = logging.getLogger(__name__)

X11_DIR = Path("/tmp/.X11-unix")  # one socket per X screen: X0 = ":0", X1 = ":1"
VIRTUAL_DISPLAY = ":99"
VIRTUAL_SCREEN = "1366x900x24"
VIRTUAL_START_SECONDS = 5.0
NO_SCREEN_MSG = "Browser can't open: no screen found. Run scripts/service.sh restart from a desktop terminal."


class NoDisplayError(RuntimeError):
    """No real or virtual screen: the headed browser can't start."""

    def __init__(self) -> None:
        super().__init__(NO_SCREEN_MSG)


_virtual: subprocess.Popen | None = None


def _number(display: str) -> str:
    """':1' / ':1.0' -> '1'."""
    return display.rsplit(":", 1)[-1].split(".")[0]


def display_works(display: str) -> bool:
    """A local display works if its X socket exists. A remote one (ssh -X, 'host:10') is trusted."""
    host = display.rsplit(":", 1)[0]
    if host and host != "unix":  # TCP (ssh X forwarding): there is no socket file to check
        return True
    return (X11_DIR / f"X{_number(display)}").exists()


def find_local_display() -> str | None:
    """The lowest-numbered X screen on this computer (the desktop is usually :0 or :1)."""
    if not X11_DIR.is_dir():
        return None
    numbers = sorted(int(p.name[1:]) for p in X11_DIR.glob("X*") if p.name[1:].isdigit())
    numbers = [n for n in numbers if f":{n}" != VIRTUAL_DISPLAY]
    return f":{numbers[0]}" if numbers else None


def default_xauthority() -> str | None:
    """Where GNOME (gdm) or a classic X login keeps the X 'password' file."""
    candidates = (Path(f"/run/user/{os.getuid()}/gdm/Xauthority"), Path.home() / ".Xauthority")
    return next((str(p) for p in candidates if p.exists()), None)


def start_virtual_display(env: MutableMapping[str, str]) -> bool:
    """Start Xvfb (a screen in memory) if it is installed. True if it is running."""
    global _virtual
    if _virtual is None or _virtual.poll() is not None:
        xvfb = shutil.which("Xvfb")
        if not xvfb:
            return False
        _virtual = subprocess.Popen(
            [xvfb, VIRTUAL_DISPLAY, "-screen", "0", VIRTUAL_SCREEN, "-nolisten", "tcp"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + VIRTUAL_START_SECONDS
        while not (X11_DIR / f"X{_number(VIRTUAL_DISPLAY)}").exists():
            if _virtual.poll() is not None or time.monotonic() > deadline:
                return False
            time.sleep(0.1)
    env["DISPLAY"] = VIRTUAL_DISPLAY
    return True


def ensure_display(env: MutableMapping[str, str] | None = None) -> str:
    """Make DISPLAY point at a working screen before Playwright opens a headed browser.

    Returns how: "existing" (already fine), "desktop" (found the desktop's screen) or
    "virtual" (Xvfb). Raises NoDisplayError if there is no screen at all.
    """
    env = os.environ if env is None else env
    current = env.get("DISPLAY")
    if current and display_works(current):
        return "existing"
    if found := find_local_display():
        env["DISPLAY"] = found
        if not env.get("XAUTHORITY") and (xauth := default_xauthority()):
            env["XAUTHORITY"] = xauth
        log.warning("DISPLAY was %r: using the desktop screen %s", current, found)
        return "desktop"
    if start_virtual_display(env):
        log.warning("No desktop screen: the browser opens on a virtual screen (Xvfb %s)", VIRTUAL_DISPLAY)
        return "virtual"
    raise NoDisplayError
