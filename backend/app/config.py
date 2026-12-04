"""App settings, loaded from environment variables and backend/.env."""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "data"

DEFAULT_SEARCHES = (
    "react hiring,node.js hiring,mern hiring,full stack developer hiring,"
    "frontend developer hiring,django hiring,javascript developer hiring,"
    "python developer hiring,vue hiring"
)


def _split(value: str) -> list[str]:
    """'a, b,,c' -> ['a', 'b', 'c']"""
    return [part.strip() for part in value.split(",") if part.strip()]


def _resolve(path: str) -> Path:
    p = Path(path).expanduser()
    return p if p.is_absolute() else BACKEND_DIR / p


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        env_ignore_empty=True,  # "KEY=" in .env means "use the default"
    )

    # Database
    DATABASE_URL: str = f"sqlite:///{BACKEND_DIR / 'job_agent.db'}"

    # LLMs
    GROQ_API_KEY: str = ""
    QWEN_MODEL: str = ""
    XAI_API_KEY: str = ""
    GROK_MODEL: str = ""

    # Email
    GMAIL_ADDRESS: str = ""
    GMAIL_APP_PASSWORD: str = ""

    # Sending safety
    DRY_RUN: bool = True
    DAILY_LIMIT: int = Field(default=70, ge=0, le=500)
    PER_DOMAIN_LIMIT: int = Field(default=2, ge=1)
    MIN_DELAY_SECONDS: int = Field(default=45, ge=0)
    MAX_DELAY_SECONDS: int = Field(default=120, ge=0)

    # Filtering
    RESUME_PATH: str = str(DATA_DIR / "Shariq-Firdous-Resume.pdf")
    PROFILE_PATH: str = str(DATA_DIR / "my_profile.json")
    MAX_YEARS_EXPERIENCE: int = Field(default=3, ge=0, le=40)
    # Comma-separated, e.g. "Remote,Bangalore,Pune". Empty = allow everything.
    ALLOWED_LOCATIONS: str = ""

    # Scraping
    SCRAPE_SEARCHES: str = DEFAULT_SEARCHES
    MAX_MINUTES_PER_SEARCH: float = Field(default=2, gt=0, le=30)
    # "chrome_profile": your installed Google Chrome + a COPY of the old project's
    #                   profile (keeps the LinkedIn login). "chromium": Playwright's
    #                   own Chromium + its own profile (log in once with --login).
    BROWSER_MODE: Literal["chrome_profile", "chromium"] = "chrome_profile"
    CHROME_PROFILE_DIR: str = str(DATA_DIR / "chrome_profile")
    BROWSER_PROFILE_DIR: str = str(DATA_DIR / "browser_profile")

    # Sending
    SENDER_NAME: str = ""
    FOLLOW_UP_DAYS: int = Field(default=6, ge=1, le=60)

    @model_validator(mode="after")
    def _check_delays(self):
        if self.MIN_DELAY_SECONDS > self.MAX_DELAY_SECONDS:
            raise ValueError("MIN_DELAY_SECONDS must be <= MAX_DELAY_SECONDS in .env")
        return self

    @property
    def allowed_locations(self) -> list[str]:
        """ALLOWED_LOCATIONS as a clean, lowercase list."""
        return [p.lower() for p in _split(self.ALLOWED_LOCATIONS)]

    @property
    def searches(self) -> list[str]:
        return _split(self.SCRAPE_SEARCHES)

    @property
    def database_url(self) -> str:
        """Like DATABASE_URL, but a relative SQLite file is placed under backend/."""
        prefix = "sqlite:///"
        url = self.DATABASE_URL
        if url.startswith(prefix) and not url.startswith(prefix + "/") and len(url) > len(prefix):
            return prefix + str(_resolve(url[len(prefix):]))
        return url

    # Relative paths in .env are relative to backend/, wherever you start the app from.
    @property
    def resume_file(self) -> Path:
        return _resolve(self.RESUME_PATH)

    @property
    def profile_file(self) -> Path:
        return _resolve(self.PROFILE_PATH)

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
