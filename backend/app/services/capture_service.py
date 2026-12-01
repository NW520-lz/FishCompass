"""Capture sources and the shared v1 queue entry point."""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from httpx import Client

from app.adapters.authorized_feed_adapter import AUTHORIZED_FEED_ID, AuthorizedFeedCollector, AuthorizedFeedError
from app.adapters.offline_adapter import OfflineCollectorError, OfflineFixtureCollectorAdapter
from app.api_errors import ApiError, utc_timestamp
from app.config import Settings
from app.db import get_connection, utc_now_iso
from app.schemas import Dataset
from app.services.ingestion_service import BatchMetadata, ingest_samples, record_batch_failure, record_capture_replay
from app.services.jobs_service import Finalize, Job, JobQueue, request_fingerprint
from app.services.matching_service import enabled_search_terms, snapshot_model_directory
from app.services.normalization import normalize_term

CAPTURE_ROUTE = "/api/v1/capture-runs"


@dataclass(frozen=True)
class CaptureSource:
    name: str
    dataset: Dataset
    fixture: str | None = None


SOURCES = {
    "offline-day1": CaptureSource("首日离线演示", "demo", "offline_day1.json"),
    "offline-day2": CaptureSource("次日离线演示", "demo", "offline_day2.json"),
    AUTHORIZED_FEED_ID: CaptureSource("授权市场数据", "market"),
}


def available_capture_sources(settings: Settings | None = None) -> dict[str, CaptureSource]:
    feed_configured = settings is not None and settings.authorized_feed_configured
    return {key: source for key, source in SOURCES.items() if source.fixture is not None or feed_configured}


def get_capture_source(source_id: str, settings: Settings | None = None) -> CaptureSource:
    sources = available_capture_sources(settings)
    if source_id not in sources:
        raise ApiError(404, "capture_source_not_found", "采集来源不存在", {"source_id": source_id})
    return sources[source_id]


def enqueue_capture(
    db_path: Path, *, source_id: str, trigger: str, scheduled_day: str | None = None,
    idempotency_key: str | None = None, connection: sqlite3.Connection | None = None,
    settings: Settings | None = None,
) -> str:
    if connection is None:
        with get_connection(db_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            return enqueue_capture(
                db_path, source_id=source_id, trigger=trigger, scheduled_day=scheduled_day,
                idempotency_key=idempotency_key, connection=conn, settings=settings,
            )
    conn = connection
    source = get_capture_source(source_id, settings)
    if scheduled_day is not None:
        existing = conn.execute(
            "SELECT job_id FROM scheduled_capture_days WHERE local_day = ?", (scheduled_day,),
        ).fetchone()
        if existing is not None:
            return existing["job_id"]

    fingerprint = request_fingerprint({"source_id": source_id})
    if idempotency_key is not None:
        existing = conn.execute(
            "SELECT fingerprint, job_id FROM job_idempotency WHERE route = ? AND key = ?",
            (CAPTURE_ROUTE, idempotency_key),
        ).fetchone()
        if existing is not None:
            if existing["fingerprint"] != fingerprint:
                raise ApiError(409, "idempotency_conflict", "此幂等键已用于不同的请求")
            return existing["job_id"]

    active = conn.execute(
        """
        SELECT id FROM jobs WHERE kind = 'capture' AND status IN ('queued', 'running')
        AND json_extract(payload_json, '$.source_id') = ? LIMIT 1
        """,
        (source_id,),
    ).fetchone()
    if active is None:
        batch = BatchMetadata(observed_at=utc_now_iso(), model_snapshot=snapshot_model_directory(conn))
        job_id = JobQueue(db_path).enqueue_in_transaction(
            conn, "capture",
            {"source_id": source_id, "trigger": trigger, "dataset": source.dataset, "batch": asdict(batch)},
            route=CAPTURE_ROUTE,
        )
    else:
        job_id = active["id"]
    if scheduled_day is not None:
        conn.execute(
            "INSERT INTO scheduled_capture_days (local_day, job_id) VALUES (?, ?)", (scheduled_day, job_id),
        )
    if idempotency_key is not None:
        conn.execute(
            "INSERT INTO job_idempotency (route, key, fingerprint, job_id) VALUES (?, ?, ?, ?)",
            (CAPTURE_ROUTE, idempotency_key, fingerprint, job_id),
        )
    return job_id


def prepare_capture(
    db_path: Path, fixtures_dir: Path, job: Job, *, settings: Settings | None = None,
) -> Finalize:
    payload = job.payload
    source = available_capture_sources(settings).get(payload["source_id"])
    if source is None:
        raise ApiError(503, "capture_source_unavailable", "采集来源当前不可用")
    batch = BatchMetadata(**payload["batch"])
    terms = enabled_search_terms(batch.model_snapshot)
    try:
        keywords = list(terms.values())
        if source.fixture is not None:
            result = OfflineFixtureCollectorAdapter(fixtures_dir, source.fixture).capture(keywords=keywords)
        else:
            assert settings is not None
            with Client(trust_env=False) as client:
                result = AuthorizedFeedCollector(
                    client, settings.authorized_feed_url, token=settings.authorized_feed_token.get_secret_value(),
                ).capture(keywords=keywords)
        observed_at = utc_timestamp(result.observed_at)
    except AuthorizedFeedError as exc:
        raise ApiError(503, "capture_source_unavailable", str(exc)) from None
    except (OfflineCollectorError, OSError, ValueError) as exc:
        raise ApiError(503, "capture_source_unavailable", "无法读取离线采集来源") from exc

    failed = {normalize_term(word) for word in result.failed_keywords}
    covered = {normalize_term(word) for word in result.covered_keywords} - failed
    batch = replace(
        batch, observed_at=observed_at,
        covered_keywords=[terms[key] for key in terms if key in covered],
        failed_keywords=[terms[key] for key in terms if key in failed],
        coverage_complete=terms.keys() <= covered,
    )

    def finalize(conn: sqlite3.Connection) -> dict:
        stored = ingest_samples(
            db_path, samples=result.samples, trigger_type=payload["trigger"],
            source=payload["source_id"], is_demo=payload["dataset"] == "demo",
            batch=batch, connection=conn,
        )
        assert stored.run is not None
        if stored.duplicate_skipped:
            record_capture_replay(conn, run_id=stored.run.id, trigger_type=payload["trigger"])
        return {"run_id": str(stored.run.id)}

    return finalize


def record_capture_failure(conn: sqlite3.Connection, job: Job, error: ApiError) -> None:
    payload = job.payload
    batch = BatchMetadata(**payload["batch"])
    record_batch_failure(
        conn, batch=replace(batch, failed_keywords=list(enabled_search_terms(batch.model_snapshot).values())),
        trigger_type=payload["trigger"], source=payload["source_id"],
        is_demo=payload["dataset"] == "demo", error=error,
    )
