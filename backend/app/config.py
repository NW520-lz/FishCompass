"""Application configuration using Pydantic settings."""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    """Runtime settings for FishCompass."""

    model_config = SettingsConfigDict(
        env_prefix="FISHCOMPASS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    db_path: Path = REPO_ROOT / "data" / "fishcompass.db"
    fixtures_dir: Path = BACKEND_DIR / "fixtures"
    frontend_dist_dir: Path = REPO_ROOT / "frontend" / "dist"
    enable_scheduler: bool = True
    scheduler_poll_seconds: int = 30
    openai_base_url: str = ""
    openai_api_key: str = ""
    openai_model: str = "deepseek-chat"
