"""SQLite-backed queue for asynchronous v1 commands."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from app.api_errors import ApiError
from app.db import get_connection, utc_now_iso

logger = logging.getLogger(__name__)


def json_payload(value: dict | list) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def request_fingerprint(value: dict) -> str:
    return hashlib.sha256(json_payload(value).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Job:
    id: str
    kind: str
    payload: dict


Finalize = Callable[[sqlite3.Connection], dict]
Handler = Callable[[Job], Finalize]
FailureHandler = Callable[[sqlite3.Connection, Job, ApiError], None]


class JobQueue:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.handlers: dict[str, Handler] = {}
        self.failure_handlers: dict[str, FailureHandler] = {}

    def register(
        self, kind: str, handler: Handler, *, on_failure: FailureHandler | None = None
    ) -> None:
        self.handlers[kind] = handler
        if on_failure is not None:
            self.failure_handlers[kind] = on_failure

    def enqueue(
        self,
        kind: str,
        payload: dict,
        *,
        route: str,
        key: str | None = None,
        fingerprint: str | None = None,
    ) -> str:
        with get_connection(self.db_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            return self.enqueue_in_transaction(
                conn, kind, payload, route=route, key=key, fingerprint=fingerprint
            )

    def enqueue_in_transaction(
        self,
        conn: sqlite3.Connection,
        kind: str,
        payload: dict,
        *,
        route: str,
        key: str | None = None,
        fingerprint: str | None = None,
    ) -> str:
        """Create the job and replay record in the caller's write transaction."""
        if key is not None:
            fingerprint = fingerprint or request_fingerprint(payload)
            existing = self.replay(conn, route=route, key=key, fingerprint=fingerprint)
            if existing is not None:
                return existing

        job_id = uuid4().hex
        conn.execute(
            "INSERT INTO jobs (id, kind, payload_json, status, created_at) VALUES (?, ?, ?, 'queued', ?)",
            (job_id, kind, json_payload(payload), utc_now_iso()),
        )
        if key is not None:
            conn.execute(
                "INSERT INTO job_idempotency (route, key, fingerprint, job_id) VALUES (?, ?, ?, ?)",
                (route, key, fingerprint, job_id),
            )
        return job_id

    def replay(self, conn: sqlite3.Connection, *, route: str, key: str, fingerprint: str) -> str | None:
        existing = conn.execute(
            "SELECT fingerprint, job_id FROM job_idempotency WHERE route = ? AND key = ?",
            (route, key),
        ).fetchone()
        if existing is None:
            return None
        if existing["fingerprint"] != fingerprint:
            raise ApiError(409, "idempotency_conflict", "此幂等键已用于不同的请求")
        return existing["job_id"]

    def get(self, job_id: str) -> dict:
        with get_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT id, kind, status, result_json, error_json FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
        if row is None:
            raise ApiError(404, "job_not_found", "任务不存在")
        return {
            "id": row["id"],
            "kind": row["kind"],
            "status": row["status"],
            "result": json.loads(row["result_json"]) if row["result_json"] else None,
            "error": json.loads(row["error_json"]) if row["error_json"] else None,
        }

    def _claim(self) -> Job | None:
        with get_connection(self.db_path) as conn:
            row = conn.execute(
                """
                UPDATE jobs SET status = 'running', started_at = ?
                WHERE id = (SELECT id FROM jobs WHERE status = 'queued' ORDER BY rowid LIMIT 1)
                RETURNING id, kind, payload_json
                """,
                (utc_now_iso(),),
            ).fetchone()
        return Job(row["id"], row["kind"], json.loads(row["payload_json"])) if row else None

    def _mark_failed(self, conn: sqlite3.Connection, job: Job, error: ApiError) -> None:
        on_failure = self.failure_handlers.get(job.kind)
        if on_failure is not None:
            conn.execute("SAVEPOINT job_failure_callback")
            try:
                on_failure(conn, job, error)
            except Exception as exc:
                conn.execute("ROLLBACK TO job_failure_callback")
                logger.error("Job %s failure callback raised %s", job.id, type(exc).__name__)
            finally:
                conn.execute("RELEASE job_failure_callback")
        conn.execute(
            """
            UPDATE jobs SET status = 'failed', error_json = ?, finished_at = ?, payload_json = '{}'
            WHERE id = ?
            """,
            (json_payload(error.error), utc_now_iso(), job.id),
        )

    def recover_interrupted(self) -> None:
        """Resume queued work and finalize jobs left running by a previous process."""
        with get_connection(self.db_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute("SELECT id, kind, payload_json FROM jobs WHERE status = 'running'").fetchall()
            for row in rows:
                job = Job(row["id"], row["kind"], json.loads(row["payload_json"]))
                self._mark_failed(conn, job, ApiError(503, "interrupted", "任务在服务重启时中断"))

    def process_next(self) -> bool:
        job = self._claim()
        if job is None:
            return False
        try:
            handler = self.handlers.get(job.kind)
            if handler is None:
                raise ApiError(503, "job_unavailable", "当前版本无法处理此任务")
            finalize = handler(job)
            with get_connection(self.db_path) as conn:
                conn.execute("BEGIN IMMEDIATE")
                result = finalize(conn)
                conn.execute(
                    """
                    UPDATE jobs SET status = 'succeeded', result_json = ?, finished_at = ?, payload_json = '{}'
                    WHERE id = ?
                    """,
                    (json_payload(result), utc_now_iso(), job.id),
                )
        except Exception as exc:
            if isinstance(exc, ApiError):
                error = exc
            else:
                logger.error("Job %s failed unexpectedly (%s)", job.id, type(exc).__name__)
                error = ApiError(500, "job_failed", "任务执行失败")
            with get_connection(self.db_path) as conn:
                conn.execute("BEGIN IMMEDIATE")
                self._mark_failed(conn, job, error)
        return True

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                if await asyncio.to_thread(self.process_next):
                    continue
            except Exception as exc:
                logger.error("Job queue iteration failed (%s)", type(exc).__name__)
            try:
                await asyncio.wait_for(stop.wait(), timeout=0.1)
            except TimeoutError:
                continue
