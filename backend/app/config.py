"""App settings, loaded from environment variables and backend/.env."""

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "data"
# Tests set JOB_AGENT_ENV_FILE="" so they NEVER read your real .env (keys, filters...).
_ENV_FILE = os.environ.get("JOB_AGENT_ENV_FILE", str(BACKEND_DIR / ".env")) or None

# Change the list with SCRAPE_SEARCHES in backend/.env (comma-separated).
DEFAULT_SEARCHES = (
    "react hiring,node.js hiring,mern hiring,full stack developer hiring,frontend developer hiring,"
    "django hiring,javascript developer hiring,python developer hiring,vue hiring,"
    # Gulf mode
    "developer hiring dubai,it support hiring dubai,hiring riyadh it,hiring doha it"
)
# A long list means a long session on LinkedIn: one run does at most this many searches.
# A longer list is rotated: the next run starts where the last one stopped.
MAX_LINKEDIN_SEARCHES = 10


def _split(value: str) -> list[str]:
    """'a, b,,c' -> ['a', 'b', 'c']"""
    return [part.strip() for part in value.split(",") if part.strip()]


def _spec(model: str) -> str:
    """'qwen/qwen3.8-27b' -> 'groq:qwen/qwen3.8-27b' (no provider given = Groq)."""
    provider, sep, name = model.partition(":")
    if not sep or provider.lower() not in ("groq", "gemini"):
        return f"groq:{model}"
    return f"{provider.lower()}:{name}"


def _resolve(path: str) -> Path:
    p = Path(path).expanduser()
    return p if p.is_absolute() else BACKEND_DIR / p


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        env_ignore_empty=True,  # "KEY=" in .env means "use the default"
    )

    # Database
    DATABASE_URL: str = f"sqlite:///{BACKEND_DIR / 'job_agent.db'}"

    # AI: free tiers of Groq and Google Gemini. Each role has a FALLBACK CHAIN of
    # "provider:model", tried in order. A model that hits its daily limit is skipped until
    # its limit resets. The reviewer always skips the model that wrote the draft.
    # Live model lists: https://console.groq.com/docs/models, https://ai.google.dev/gemini-api/docs/models
    GROQ_API_KEY: str = ""
    GEMINI_API_KEY: str = ""  # optional: gemini:* models are skipped without it
    WRITER_MODELS: str = "groq:qwen/qwen3.8-27b,groq:openai/gpt-oss-20b,gemini:gemini-3.8-flash"
    REVIEWER_MODELS: str = (
        "groq:openai/gpt-oss-120b,gemini:gemini-3.8-flash,"
        "groq:openai/gpt-oss-20b,gemini:gemini-3.5-flash-lite"
    )

    # Email
    GMAIL_ADDRESS: str = ""
    GMAIL_APP_PASSWORD: str = ""

    # Sending safety
    DRY_RUN: bool = True
    DAILY_LIMIT: int = Field(default=100, ge=0, le=500)  # new emails + follow-ups
    PER_DOMAIN_LIMIT: int = Field(default=2, ge=1)
    MIN_DELAY_SECONDS: int = Field(default=45, ge=0)
    MAX_DELAY_SECONDS: int = Field(default=120, ge=0)

    # Filtering
    RESUME_PATH: str = str(DATA_DIR / "Shariq-Firdous-Resume.pdf")
    PROFILE_PATH: str = str(DATA_DIR / "my_profile.json")
    MAX_YEARS_EXPERIENCE: int = Field(default=4, ge=0, le=40)
    # Gulf mode: onsite computer jobs in the UAE, Saudi Arabia and Qatar (see app/gulf.py)
    GULF_MODE: bool = True
    # Words that make a job's location OK. A post naming ANOTHER city/country without one of
    # these is rejected (onsite elsewhere). A post that doesn't say where is left to the AI.
    # Empty = allow everything.
    ALLOWED_LOCATIONS: str = (
        "remote,work from home,wfh,srinagar,jammu,kashmir,j&k,"
        "bangalore,bengaluru,blr,hyderabad,hyd,secunderabad"
    )
    # My stack: told to the AI relevance check (only jobs whose MAIN skills are these).
    MY_STACK: str = "MERN, React, Node.js, Full Stack, Frontend, Backend, Python, Django, Vue, JavaScript"

    # Scraping
    SCRAPE_SEARCHES: str = DEFAULT_SEARCHES
    MAX_MINUTES_PER_SEARCH: float = Field(default=2, gt=0, le=30)
    # "chrome_profile": your installed Google Chrome + a COPY of the old project's
    #                   profile (keeps the LinkedIn login). "chromium": Playwright's
    #                   own Chromium + its own profile (log in once with --login).
    BROWSER_MODE: Literal["chrome_profile", "chromium"] = "chrome_profile"
    CHROME_PROFILE_DIR: str = str(DATA_DIR / "chrome_profile")
    BROWSER_PROFILE_DIR: str = str(DATA_DIR / "browser_profile")
    # Instahyre clicker: its OWN Chrome profile (you log in once with python -m app.instahyre --login)
    INSTAHYRE_PROFILE_DIR: str = str(DATA_DIR / "instahyre_profile")

    # Sending
    SENDER_NAME: str = ""
    FOLLOW_UP_DAYS: int = Field(default=5, ge=1, le=60)  # one follow-up after this many days

    # Automation (the scheduler in app/automation.py)
    # AUTO_SEND=false: runs still scrape, draft and check replies, but never send by themselves.
    AUTO_SEND: bool = False
    RUN_SCHEDULER: bool = True  # tests turn this off
    SCHEDULE_HOURS: float = Field(default=2, ge=0.25, le=24)  # draft, check replies, send
    # LinkedIn safety: at most 2 scrapes a day, at random times between these hours (local time),
    # at least LINKEDIN_MIN_GAP_HOURS apart. "Unusual traffic" -> no LinkedIn for 48 hours.
    LINKEDIN_SCRAPES_PER_DAY: int = Field(default=2, ge=0, le=2)
    LINKEDIN_START_HOUR: int = Field(default=9, ge=0, le=23)
    LINKEDIN_END_HOUR: int = Field(default=21, ge=1, le=24)
    LINKEDIN_MIN_GAP_HOURS: float = Field(default=4, ge=0, le=12)
    UNUSUAL_TRAFFIC_PAUSE_HOURS: int = Field(default=48, ge=1, le=24 * 14)
    MAX_DRAFTS_PER_RUN: int = Field(default=20, ge=0, le=200)  # caps AI cost per run
    MIN_REVIEW_SCORE: int = Field(default=8, ge=1, le=10)  # reviewer score needed to auto-send
    # Sending pauses only when BOTH are true in the last 24 h: at least MIN_BOUNCES_TO_PAUSE
    # bounces AND a bounce rate above MAX_BOUNCE_RATE (1 of 9 is bad luck, not a pattern).
    MAX_BOUNCE_RATE: float = Field(default=0.05, ge=0, le=1)
    MIN_BOUNCES_TO_PAUSE: int = Field(default=3, ge=1, le=100)
    DAILY_SUMMARY_HOUR: int = Field(default=21, ge=0, le=23)  # 21 = 9 PM, your local time
    # Other job sources (app/sources): they only FIND jobs, nothing is submitted on a website.
    REMOTE_BOARDS_EVERY_HOURS: float = Field(default=6, ge=6, le=48)  # Remotive allows 4 calls a day
    COMPANY_BOARDS_HOUR: int = Field(default=7, ge=0, le=23)  # once a day, local time
    JOB_ALERTS_EVERY_HOURS: float = Field(default=3, ge=1, le=24)  # job-alert emails in Gmail
    JOB_ALERTS_LOOKBACK_DAYS: int = Field(default=7, ge=1, le=60)

    # Reply tracking (Gmail IMAP, same app password as sending)
    IMAP_HOST: str = "imap.gmail.com"
    REPLY_LOOKBACK_DAYS: int = Field(default=14, ge=1, le=90)

    # Notifications: Telegram if both are set, otherwise a desktop notification
    TELEGRAM_BOT_TOKEN: str = ""
    TELEGRAM_CHAT_ID: str = ""
    DESKTOP_NOTIFICATIONS: bool = True

    @model_validator(mode="after")
    def _check_delays(self) -> "Settings":
        if self.MIN_DELAY_SECONDS > self.MAX_DELAY_SECONDS:
            raise ValueError("MIN_DELAY_SECONDS must be <= MAX_DELAY_SECONDS in .env")
        return self

    @property
    def allowed_locations(self) -> list[str]:
        """ALLOWED_LOCATIONS as a clean, lowercase list."""
        return [p.lower() for p in _split(self.ALLOWED_LOCATIONS)]

    @property
    def searches(self) -> list[str]:
        """The first MAX_LINKEDIN_SEARCHES (a manual "Start scraping" uses these)."""
        return self.all_searches[:MAX_LINKEDIN_SEARCHES]

    @property
    def all_searches(self) -> list[str]:
        return _split(self.SCRAPE_SEARCHES)

    @property
    def writer_models(self) -> list[str]:
        return [_spec(m) for m in _split(self.WRITER_MODELS)]

    @property
    def reviewer_models(self) -> list[str]:
        return [_spec(m) for m in _split(self.REVIEWER_MODELS)]

    @property
    def database_url(self) -> str:
        """Like DATABASE_URL, but a relative SQLite file is placed under backend/."""
        prefix = "sqlite:///"
        url = self.DATABASE_URL
        if url.startswith(prefix) and not url.startswith(prefix + "/") and len(url) > len(prefix):
            return prefix + str(_resolve(url[len(prefix) :]))
        return url

    # Relative paths in .env are relative to backend/, wherever you start the app from.
    @property
    def resume_file(self) -> Path:
        return _resolve(self.RESUME_PATH)

    @property
    def profile_file(self) -> Path:
        return _resolve(self.PROFILE_PATH)

    @property
    def instahyre_profile_dir(self) -> Path:
        return _resolve(self.INSTAHYRE_PROFILE_DIR)

    @property
    def browser_profile_dir(self) -> Path:
        """The profile folder the scraper uses, depending on BROWSER_MODE."""
        if self.BROWSER_MODE == "chrome_profile":
            return _resolve(self.CHROME_PROFILE_DIR)
        return _resolve(self.BROWSER_PROFILE_DIR)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
