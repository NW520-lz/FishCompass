"""Collector adapter protocol and normalized sample structure."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(slots=True)
class NormalizedSample:
    """Canonical product sample returned by every collector or import adapter."""

    item_id: str
    title: str
    url: str
    seller_id: str | None = None
    seller_name: str | None = None
    price: float | None = None
    want_count: int | None = None
    view_count: int | None = None
    source: str = "unknown"
    observed_at: str = ""
    matched_keywords: list[str] = field(default_factory=list)
    is_demo: bool = False
    price_fen: int | None = None
    description: str | None = None
    cover_url: str | None = None
    detail_source: bool = False


@dataclass(slots=True)
class CaptureResult:
    samples: list[NormalizedSample]
    covered_keywords: list[str]
    failed_keywords: list[str]
    observed_at: str


class CaptureAdapter(Protocol):
    def capture(self, *, keywords: list[str]) -> CaptureResult:
        ...


class CollectorAdapter(Protocol):
    """Protocol for pluggable data collection adapters."""

    def collect(self, *, keywords: list[str] | None = None) -> list[NormalizedSample]:
        """Collect normalized product samples."""
        ...
