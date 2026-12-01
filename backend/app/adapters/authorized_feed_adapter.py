"""Read market observations from an operator-authorized HTTPS feed."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import httpx

from app.adapters.collector_base import CaptureResult
from app.adapters.file_import_adapter import normalize_v1_observation
from app.api_errors import utc_timestamp
from app.services.normalization import normalize_term

AUTHORIZED_FEED_ID = "authorized-feed"


class AuthorizedFeedError(RuntimeError):
    """A feed failure safe to expose in the workbench."""


class AuthorizedFeedCollector:
    def __init__(self, client: httpx.Client, url: str, *, token: str = "") -> None:
        self.client = client
        self.url = url
        self.token = token

    def collect(self, *, keywords: list[str]) -> CaptureResult:
        return self.capture(keywords=keywords)

    def capture(self, *, keywords: list[str]) -> CaptureResult:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        try:
            if urlsplit(self.url).scheme != "https":
                raise ValueError
            response = self.client.post(
                self.url, json={"keywords": keywords}, headers=headers,
                timeout=10, follow_redirects=False,
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError
            observed_at = payload.get("observed_at")
            observations = payload.get("observations")
            if not isinstance(observed_at, str) or not isinstance(observations, list):
                raise ValueError
            observed_at = utc_timestamp(observed_at)
            requested = {normalize_term(word): word for word in keywords}
            covered = _coverage(payload.get("covered_keywords"), requested)
            failed = _coverage(payload.get("failed_keywords"), requested)
            if covered & failed:
                raise ValueError
            samples = [
                normalize_v1_observation(row, source=AUTHORIZED_FEED_ID, is_demo=False, observed_at=observed_at)
                for row in observations
            ]
            for sample in samples:
                _validate_product_url(sample.url)
                if sample.cover_url is not None:
                    _validate_product_url(sample.cover_url)
            return CaptureResult(
                samples=samples,
                covered_keywords=[word for key, word in requested.items() if key in covered],
                failed_keywords=[word for key, word in requested.items() if key not in covered],
                observed_at=observed_at,
            )
        except (httpx.HTTPError, httpx.InvalidURL, ValueError):
            raise AuthorizedFeedError("授权数据源请求失败或响应格式无效") from None


def _coverage(values: Any, requested: dict[str, str]) -> set[str]:
    if not isinstance(values, list) or any(not isinstance(word, str) for word in values):
        raise ValueError
    terms = {normalize_term(word) for word in values}
    if "" in terms or not terms <= requested.keys():
        raise ValueError
    return terms


def _validate_product_url(value: str) -> None:
    url = urlsplit(value)
    if url.scheme not in {"http", "https"} or not url.hostname or url.username is not None:
        raise ValueError
