"""App settings, loaded from environment variables and backend/.env."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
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
    DAILY_LIMIT: int = 70
    PER_DOMAIN_LIMIT: int = 2
    MIN_DELAY_SECONDS: int = 45
    MAX_DELAY_SECONDS: int = 120

    # Filtering
    RESUME_PATH: str = ""
    MAX_YEARS_EXPERIENCE: int = 3
    # Comma-separated, e.g. "Remote,Bangalore,Pune". Empty = allow everything.
    ALLOWED_LOCATIONS: str = ""

    @property
    def allowed_locations(self) -> list[str]:
        """ALLOWED_LOCATIONS split into a clean, lowercase list."""
        return [p.strip().lower() for p in self.ALLOWED_LOCATIONS.split(",") if p.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
