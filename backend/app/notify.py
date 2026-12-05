"""Tell you when something happens (a recruiter replied, sending stopped, daily summary).

  1. Telegram, if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are set in .env
  2. otherwise a desktop notification (notify-send), if DESKTOP_NOTIFICATIONS=true
Every message is also logged and kept in a short list the Dashboard shows.
A failing notification never breaks the run that sent it.
"""

import json
import logging
import shutil
import subprocess
import urllib.request
from collections import deque
from datetime import UTC, datetime

from app.config import settings

log = logging.getLogger(__name__)

recent: deque = deque(maxlen=20)  # newest last; shown on the Dashboard


def notify(title: str, text: str) -> str:
    """Send one notification. Returns where it went: telegram / desktop / log."""
    log.info("NOTIFY %s: %s", title, text)
    channel = "log"
    if settings.TELEGRAM_BOT_TOKEN and settings.TELEGRAM_CHAT_ID:
        channel = "telegram" if _telegram(f"{title}\n{text}") else "log"
    elif settings.DESKTOP_NOTIFICATIONS:
        channel = "desktop" if _desktop(title, text) else "log"
    recent.append(
        {"at": datetime.now(UTC).isoformat(), "title": title, "text": text, "channel": channel}
    )
    return channel


def _telegram(text: str) -> bool:
    url = f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/sendMessage"
    data = json.dumps({"chat_id": settings.TELEGRAM_CHAT_ID, "text": text[:4000]}).encode()
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status == 200
    except Exception as exc:  # the error text can contain the URL (= the bot token): never log it
        log.warning("Telegram notification failed: %s", type(exc).__name__)
        return False


def _desktop(title: str, text: str) -> bool:
    if not shutil.which("notify-send"):
        return False
    try:
        subprocess.run(
            ["notify-send", "--app-name=Job Agent", title, text[:500]],
            timeout=5,
            check=False,
            capture_output=True,
        )
        return True
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Desktop notification failed: %s", type(exc).__name__)
        return False
