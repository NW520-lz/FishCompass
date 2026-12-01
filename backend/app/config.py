"""Application configuration using Pydantic settings."""

import re
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import SecretStr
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

    authorized_feed_url: str = ""
    authorized_feed_token: SecretStr = SecretStr("")

    @property
    def authorized_feed_configured(self) -> bool:
        url = self.authorized_feed_url
        token = self.authorized_feed_token.get_secret_value()
        if not url or not re.fullmatch(r"[A-Za-z0-9._~+/=-]+", token):
            return False
        if "\\" in url or any(char.isspace() or ord(char) < 32 for char in url):
            return False
        try:
            parts = urlsplit(url)
            return (
                parts.scheme == "https" and bool(parts.hostname)
                and parts.username is None and parts.password is None
                and not parts.fragment and not parts.query
                and (parts.port is None or 0 < parts.port <= 65535)
            )
        except ValueError:
            return False
