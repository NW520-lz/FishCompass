"""Offline fixture collector adapter sharing the exact same normalization contract."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from app.adapters.collector_base import CaptureResult, NormalizedSample
from app.adapters.file_import_adapter import parse_json_bytes


class OfflineCollectorError(RuntimeError):
    """Raised when offline collector simulates or encounters an unrecoverable error."""


class OfflineFixtureCollectorAdapter:
    """Loads curated offline JSON fixture files tagged as demo/offline samples."""

    def __init__(
        self,
        fixtures_dir: Path,
        fixture_name: str = "offline_day1.json",
        *,
        simulate_failure: bool = False,
    ) -> None:
        self.fixtures_dir = fixtures_dir
        self.fixture_name = fixture_name
        self.simulate_failure = simulate_failure

    def capture(self, *, keywords: list[str]) -> CaptureResult:
        samples = self.collect(keywords=keywords)
        return CaptureResult(samples, keywords, [], datetime.now(timezone.utc).isoformat())

    def collect(self, *, keywords: list[str] | None = None) -> list[NormalizedSample]:
        if self.simulate_failure:
            raise OfflineCollectorError("模拟采集失败：目标页面触发滑块风控或网络超时")

        fixture_path = (self.fixtures_dir / self.fixture_name).resolve()
        if not fixture_path.is_file() or fixture_path.parent != self.fixtures_dir.resolve():
            raise OfflineCollectorError(f"找不到离线样本文件: {self.fixture_name}")

        samples = parse_json_bytes(
            fixture_path.read_bytes(),
            default_source=f"offline_fixture:{self.fixture_name}",
            default_is_demo=True,
        )
        # Keep all fixture samples if keywords are empty; otherwise filter only when explicitly requested
        if keywords:
            lowered_kw = {k.strip().lower() for k in keywords if k.strip()}
            if lowered_kw:
                filtered = [
                    s
                    for s in samples
                    if any(
                        kw in s.title.lower() or any(kw in mk.lower() for mk in s.matched_keywords)
                        for kw in lowered_kw
                    )
                ]
                return filtered
        return samples
