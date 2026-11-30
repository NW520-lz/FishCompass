"""Pytest fixtures providing isolated per-test SQLite DB and FastAPI TestClient."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    return Settings(
        db_path=tmp_path / "test_fishcompass.db",
        fixtures_dir=BACKEND_DIR / "fixtures",
        frontend_dist_dir=tmp_path / "no_dist",
        enable_scheduler=False,
    )


@pytest.fixture()
def client(test_settings: Settings) -> TestClient:
    app = create_app(test_settings)
    with TestClient(app) as c:
        yield c
