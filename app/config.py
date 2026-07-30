"""
Application configuration using pydantic-settings.

All settings are loaded from environment variables or .env file.
Follows the 12-Factor App methodology — no hardcoded values.
"""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    DATABASE_URL: str = "sqlite:///./scheduler.db"
    POLL_INTERVAL_SECONDS: int = 2
    WORKER_POOL_SIZE: int = 4
    MAX_RETRY_DEFAULT: int = 3
    RETRY_BASE_DELAY_SECONDS: int = 2
    LOG_LEVEL: str = "INFO"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}



settings = Settings()
