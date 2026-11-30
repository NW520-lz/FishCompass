"""Queue integration for file imports."""

from __future__ import annotations

import base64
import csv
import sqlite3
from pathlib import Path

from app.adapters.file_import_adapter import parse_v1_import
from app.api_errors import ApiError
from app.db import utc_now_iso
from app.services.ingestion_service import BatchMetadata, ingest_samples
from app.services.jobs_service import Finalize, Job, json_payload


def prepare_import(db_path: Path, job: Job) -> Finalize:
    payload = job.payload
    batch = BatchMetadata(**payload["batch"])
    try:
        samples = parse_v1_import(
            base64.b64decode(payload["content"]),
            file_format=payload["file_format"],
            source=payload["source_name"],
            is_demo=payload["dataset"] == "demo",
            observed_at=batch.observed_at,
        )
    except (ValueError, csv.Error, RecursionError) as exc:
        raise ApiError(422, "invalid_import", "无法读取商品观察文件", {"file": str(exc)}) from exc

    def finalize(conn: sqlite3.Connection) -> dict:
        result = ingest_samples(
            db_path,
            samples=samples,
            trigger_type=f"{payload['file_format']}_import",
            source=payload["source_name"],
            is_demo=payload["dataset"] == "demo",
            batch=batch,
            connection=conn,
        )
        assert result.run is not None
        return {"run_id": str(result.run.id)}

    return finalize


def record_import_failure(conn: sqlite3.Connection, job: Job, error: ApiError) -> None:
    payload = job.payload
    batch = BatchMetadata(**payload["batch"])
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO collection_runs (
            trigger_type, source, is_demo, status, observed_at, started_at, finished_at,
            covered_keywords_json, model_snapshot_json, error_message
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            f"{payload['file_format']}_import",
            payload["source_name"],
            int(payload["dataset"] == "demo"),
            "interrupted" if error.error["code"] == "interrupted" else "failed",
            batch.observed_at,
            now,
            now,
            json_payload(batch.covered_keywords),
            json_payload(batch.model_snapshot),
            error.error["message"],
        ),
    )
