"""Ingestion service for writing collection runs, deduplicated products, and historical snapshots."""

from __future__ import annotations

import json
import sqlite3
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from app.adapters.collector_base import NormalizedSample
from app.api_errors import ApiError, response_timestamp
from app.db import get_connection, json_loads_list, utc_now_iso
from app.schemas import (
    CaptureRunV1,
    CollectionRunOut,
    Dataset,
    ImportResultOut,
    ObservationV1,
    ProductObservationOut,
    ProductSummaryOut,
)
from app.services.matching_service import compile_title_classifier
from app.services.normalization import (
    compute_batch_fingerprint,
    deduplicate_samples,
    legacy_price_to_fen,
)

BROWSER_MARKET = "browser_market"


@dataclass(frozen=True)
class BatchMetadata:
    observed_at: str
    covered_keywords: list[str] = field(default_factory=list)
    coverage_complete: bool = False
    model_snapshot: list[dict] = field(default_factory=list)
    declared_coverage_complete: bool | None = None
    failed_keywords: list[str] = field(default_factory=list)

    def fingerprint_metadata(self) -> dict:
        # Preserve the original import fingerprint shape. A directory edit is
        # independent of whether the user has already submitted the same batch.
        return {
            **({"failed_keywords": self.failed_keywords} if self.failed_keywords else {}),
            "observed_at": self.observed_at,
            "covered_keywords": self.covered_keywords,
            "coverage_complete": (
                self.coverage_complete if self.declared_coverage_complete is None else self.declared_coverage_complete
            ),
            "model_snapshot": [],
        }


def _row_to_run(row) -> CollectionRunOut:
    return CollectionRunOut(
        id=row["id"],
        trigger_type=row["trigger_type"],
        source=row["source"],
        is_demo=bool(row["is_demo"]),
        status=row["status"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        total_received=row["total_received"],
        unique_items_count=row["unique_items_count"],
        new_observations_count=row["new_observations_count"],
        error_message=row["error_message"],
    )


def _row_to_observation(row) -> ProductObservationOut:
    return ProductObservationOut(
        id=row["id"],
        run_id=row["run_id"],
        item_id=row["item_id"],
        title=row["title"],
        url=row["url"],
        seller_id=row["seller_id"],
        seller_name=row["seller_name"],
        price=row["price"],
        want_count=row["want_count"],
        view_count=row["view_count"],
        source=row["source"],
        is_demo=bool(row["is_demo"]),
        matched_keywords=json_loads_list(row["matched_keywords_json"]),
        observed_at=row["observed_at"],
    )


def ingest_samples(
    db_path: Path,
    *,
    samples: list[NormalizedSample],
    trigger_type: str,
    source: str,
    is_demo: bool,
    run_at: str | None = None,
    batch: BatchMetadata | None = None,
    connection: sqlite3.Connection | None = None,
) -> ImportResultOut:
    """Ingest a batch of samples idempotently and update product snapshots."""
    if not samples and batch is None:
        raise ValueError("样本列表为空，无法入库")

    deduped = deduplicate_samples(samples, prefer_details=batch is not None)
    fingerprint = compute_batch_fingerprint(
        source=source,
        is_demo=is_demo,
        deduped_samples=deduped,
        metadata=batch.fingerprint_metadata() if batch is not None else None,
    )
    now = run_at or utc_now_iso()

    with (nullcontext(connection) if connection is not None else get_connection(db_path)) as conn:
        if connection is None:
            conn.execute("BEGIN IMMEDIATE")
        existing_run = conn.execute(
            """
            SELECT * FROM collection_runs
            WHERE status = 'success' AND batch_fingerprint = ?
            ORDER BY id DESC LIMIT 1
            """,
            (fingerprint,),
        ).fetchone()

        if existing_run is not None:
            return ImportResultOut(
                run=_row_to_run(existing_run),
                duplicate_skipped=True,
                total_received=len(samples),
                unique_items_count=len(deduped),
                new_observations_count=0,
                message=f"检测到相同批次数据（run #{existing_run['id']}），已跳过重复入账，计数未增加。",
            )

        cursor = conn.execute(
            """
            INSERT INTO collection_runs (
                trigger_type, source, is_demo, status, batch_fingerprint,
                started_at, finished_at, total_received, unique_items_count, new_observations_count,
                observed_at, covered_keywords_json, coverage_complete, model_snapshot_json, failed_keywords_json
            ) VALUES (?, ?, ?, 'success', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trigger_type,
                source,
                1 if is_demo else 0,
                fingerprint,
                now,
                now,
                len(samples),
                len(deduped),
                len(deduped),
                batch.observed_at if batch is not None else None,
                json.dumps(batch.covered_keywords, ensure_ascii=False) if batch is not None else "[]",
                int(batch.coverage_complete) if batch is not None else 0,
                json.dumps(batch.model_snapshot, ensure_ascii=False) if batch is not None else "[]",
                json.dumps(batch.failed_keywords, ensure_ascii=False) if batch is not None else "[]",
            ),
        )
        run_id = int(cursor.lastrowid)

        members = []
        if batch is not None and batch.model_snapshot:
            model_ids = {row["id"] for row in conn.execute("SELECT id FROM monitored_models")}
            classify = compile_title_classifier(batch.model_snapshot)
        else:
            model_ids = set()
            classify = None

        for item in deduped:
            obs_time = item.observed_at or now
            kw_json = json.dumps(item.matched_keywords, ensure_ascii=False)

            row_demo = is_demo if batch is not None else (item.is_demo or is_demo)

            conn.execute(
                """
                INSERT INTO products (
                    item_id, latest_title, latest_url, latest_seller_id, latest_seller_name,
                    latest_price, latest_want_count, latest_view_count, latest_source, is_demo,
                    first_observed_at, last_observed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (item_id) DO UPDATE SET
                    latest_title = excluded.latest_title,
                    latest_url = excluded.latest_url,
                    latest_seller_id = excluded.latest_seller_id,
                    latest_seller_name = excluded.latest_seller_name,
                    latest_price = excluded.latest_price,
                    latest_want_count = excluded.latest_want_count,
                    latest_view_count = excluded.latest_view_count,
                    latest_source = excluded.latest_source,
                    is_demo = excluded.is_demo,
                    last_observed_at = excluded.last_observed_at
                WHERE excluded.is_demo < products.is_demo OR (
                    excluded.is_demo = products.is_demo
                    AND julianday(excluded.last_observed_at) >= julianday(products.last_observed_at)
                )
                """,
                (
                    item.item_id,
                    item.title,
                    item.url,
                    item.seller_id,
                    item.seller_name,
                    item.price,
                    item.want_count,
                    item.view_count,
                    item.source or source,
                    int(row_demo),
                    obs_time,
                    obs_time,
                ),
            )

            observation = conn.execute(
                """
                INSERT INTO product_observations (
                    run_id, item_id, title, url, seller_id, seller_name,
                    price, want_count, view_count, source, is_demo,
                    matched_keywords_json, observed_at, price_fen, description, cover_url
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    item.item_id,
                    item.title,
                    item.url,
                    item.seller_id,
                    item.seller_name,
                    item.price,
                    item.want_count,
                    item.view_count,
                    item.source or source,
                    int(row_demo),
                    kw_json,
                    obs_time,
                    item.price_fen,
                    item.description,
                    item.cover_url,
                ),
            )

            conn.execute(
                """
                UPDATE products
                SET
                    first_observed_at = COALESCE(
                        (
                            SELECT po.observed_at
                            FROM product_observations po
                            WHERE po.item_id = products.item_id AND po.is_demo = products.is_demo
                            ORDER BY julianday(po.observed_at) ASC, po.id ASC
                            LIMIT 1
                        ),
                        products.first_observed_at
                    ),
                    observation_count = (
                        SELECT COUNT(*)
                        FROM product_observations po
                        WHERE po.item_id = products.item_id AND po.is_demo = products.is_demo
                    )
                WHERE item_id = ?
                """,
                (item.item_id,),
            )

            if classify is not None:
                members.extend(
                    (run_id, model_id, observation.lastrowid)
                    for model_id in classify(item.title) & model_ids
                )
        conn.executemany(
            "INSERT INTO run_model_observations (run_id, model_id, observation_id) VALUES (?, ?, ?)", members,
        )
        run_row = conn.execute("SELECT * FROM collection_runs WHERE id = ?", (run_id,)).fetchone()

    return ImportResultOut(
        run=_row_to_run(run_row),
        duplicate_skipped=False,
        total_received=len(samples),
        unique_items_count=len(deduped),
        new_observations_count=len(deduped),
        message=f"成功入库 {len(deduped)} 条去重商品样本（原始 {len(samples)} 条）。",
    )


def record_failed_run(
    db_path: Path,
    *,
    trigger_type: str,
    source: str,
    is_demo: bool,
    error_message: str,
    run_at: str | None = None,
) -> CollectionRunOut:
    """Record a failed collection run without modifying existing successful samples."""
    now = run_at or utc_now_iso()
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO collection_runs (
                trigger_type, source, is_demo, status, batch_fingerprint,
                started_at, finished_at, total_received, unique_items_count, new_observations_count, error_message
            ) VALUES (?, ?, ?, 'failed', NULL, ?, ?, 0, 0, 0, ?)
            """,
            (trigger_type, source, 1 if is_demo else 0, now, now, error_message),
        )
        row = conn.execute("SELECT * FROM collection_runs WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return _row_to_run(row)


def list_runs(db_path: Path, limit: int = 30) -> list[CollectionRunOut]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM collection_runs ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [_row_to_run(row) for row in rows]


def get_run_by_id(db_path: Path, run_id: int) -> CollectionRunOut | None:
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM collection_runs WHERE id = ?", (run_id,)).fetchone()
    return _row_to_run(row) if row is not None else None


def get_latest_success_run(db_path: Path) -> CollectionRunOut | None:
    with get_connection(db_path) as conn:
        row = conn.execute(
            """SELECT * FROM collection_runs WHERE status = 'success' AND replayed_run_id IS NULL
               AND trigger_type != ? ORDER BY id DESC LIMIT 1""",
            (BROWSER_MARKET,),
        ).fetchone()
    return _row_to_run(row) if row is not None else None


def get_latest_run(db_path: Path) -> CollectionRunOut | None:
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM collection_runs WHERE trigger_type != ? ORDER BY id DESC LIMIT 1",
            (BROWSER_MARKET,),
        ).fetchone()
    return _row_to_run(row) if row is not None else None


def list_products(
    db_path: Path,
    *,
    q: str = "",
    source: str = "",
    is_demo: bool | None = None,
    missing_only: bool = False,
    run_id: int | None = None,
) -> list[ProductSummaryOut]:
    """List deduplicated products with latest metrics and matched keywords."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            WITH history AS (
                SELECT *,
                    FIRST_VALUE(observed_at) OVER (
                        PARTITION BY item_id, is_demo ORDER BY julianday(observed_at), id
                    ) AS first_observed_at,
                    COUNT(*) OVER (PARTITION BY item_id, is_demo) AS observation_count
                FROM product_observations
                WHERE (? IS NULL OR is_demo = ?)
            ), latest AS (
                SELECT *, ROW_NUMBER() OVER (
                    PARTITION BY item_id ORDER BY is_demo, julianday(observed_at) DESC, id DESC
                ) AS choice
                FROM history
                WHERE (? IS NULL OR run_id = ?)
            )
            SELECT * FROM latest WHERE choice = 1
            ORDER BY julianday(observed_at) DESC, item_id
            """,
            (is_demo, is_demo, run_id, run_id),
        ).fetchall()

    results: list[ProductSummaryOut] = []
    q_low = q.strip().lower()
    src_low = source.strip().lower()
    for row in rows:
        title = row["title"]
        url = row["url"]
        seller_id = row["seller_id"]
        seller_name = row["seller_name"]
        price = row["price"]
        want_count = row["want_count"]
        view_count = row["view_count"]
        row_source = row["source"]
        row_demo = bool(row["is_demo"])
        keywords = json_loads_list(row["matched_keywords_json"])

        if q_low:
            haystack = " ".join(
                [row["item_id"], title, seller_id or "", seller_name or "", " ".join(keywords)]
            ).lower()
            if q_low not in haystack:
                continue
        if src_low and src_low not in row_source.lower():
            continue
        if missing_only and (
            seller_id is not None
            and price is not None
            and want_count is not None
            and view_count is not None
        ):
            continue

        results.append(
            ProductSummaryOut(
                item_id=row["item_id"],
                latest_title=title,
                latest_url=url,
                latest_seller_id=seller_id,
                latest_seller_name=seller_name,
                latest_price=price,
                latest_want_count=want_count,
                latest_view_count=view_count,
                latest_source=row_source,
                is_demo=row_demo,
                first_observed_at=row["first_observed_at"],
                last_observed_at=row["observed_at"],
                observation_count=row["observation_count"],
                matched_keywords=keywords,
            )
        )
    return results


def get_product_history(
    db_path: Path, item_id: str, *, is_demo: bool | None = None
) -> list[ProductObservationOut]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM product_observations
            WHERE item_id = ? AND is_demo = COALESCE(?, (
                SELECT min(is_demo) FROM product_observations WHERE item_id = ?
            ))
            ORDER BY julianday(observed_at) DESC, id DESC
            """,
            (item_id, is_demo, item_id),
        ).fetchall()
    return [_row_to_observation(row) for row in rows]


def record_capture_replay(conn: sqlite3.Connection, *, run_id: int, trigger_type: str) -> None:
    """Record a fresh execution without writing a second copy of the sampled evidence."""
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO collection_runs (
            trigger_type, source, is_demo, status, observed_at, started_at, finished_at,
            covered_keywords_json, coverage_complete, model_snapshot_json, failed_keywords_json, replayed_run_id
        )
        SELECT ?, source, is_demo, status, observed_at, ?, ?,
            covered_keywords_json, coverage_complete, model_snapshot_json, failed_keywords_json, id
        FROM collection_runs WHERE id = ?
        """,
        (trigger_type, now, now, run_id),
    )


def record_batch_failure(
    conn: sqlite3.Connection, *, batch: BatchMetadata, trigger_type: str,
    source: str, is_demo: bool, error: ApiError,
) -> None:
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO collection_runs (
            trigger_type, source, is_demo, status, observed_at, started_at, finished_at,
            covered_keywords_json, model_snapshot_json, failed_keywords_json, error_message
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            trigger_type, source, int(is_demo),
            "interrupted" if error.error["code"] == "interrupted" else "failed",
            batch.observed_at, now, now, json.dumps(batch.covered_keywords, ensure_ascii=False),
            json.dumps(batch.model_snapshot, ensure_ascii=False),
            json.dumps(batch.failed_keywords, ensure_ascii=False), error.error["message"],
        ),
    )


def capture_run_v1(row: sqlite3.Row) -> CaptureRunV1:
    complete = bool(row["coverage_complete"])
    status = row["status"]
    if status == "success":
        status = "succeeded" if complete else "partial"
    return CaptureRunV1(
        id=str(row["replayed_run_id"] or row["id"]),
        dataset="demo" if row["is_demo"] else "market",
        source_name=row["source"],
        observed_at=response_timestamp(row["observed_at"] or row["started_at"]),
        covered_keywords=json_loads_list(row["covered_keywords_json"]),
        coverage_complete=complete,
        failed_keywords=json_loads_list(row["failed_keywords_json"]),
        status=status,
        observation_count=(
            row["dataset_observation_count"]
            if "dataset_observation_count" in row.keys()
            else row["new_observations_count"]
        ),
        started_at=response_timestamp(row["started_at"]),
        finished_at=response_timestamp(row["finished_at"]) if row["finished_at"] else None,
    )


def _capture_run_rows(
    conn: sqlite3.Connection, dataset: Dataset, *, include_browser: bool = True,
) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT cr.*, (
            SELECT COUNT(*) FROM product_observations po
            WHERE po.run_id = COALESCE(cr.replayed_run_id, cr.id) AND po.is_demo = cr.is_demo
        ) AS dataset_observation_count
        FROM collection_runs cr WHERE cr.is_demo = ? AND (? OR cr.trigger_type != ?)
        """,
        (int(dataset == "demo"), include_browser, BROWSER_MARKET),
    ).fetchall()


def list_capture_runs_v1(db_path: Path, dataset: Dataset) -> list[CaptureRunV1]:
    with get_connection(db_path) as conn:
        runs = [
            capture_run_v1(row) for row in _capture_run_rows(conn, dataset) if row["replayed_run_id"] is None
        ]
    return sorted(runs, key=lambda run: (datetime.fromisoformat(run.observed_at), int(run.id)), reverse=True)


def select_board_runs(
    conn: sqlite3.Connection, dataset: Dataset,
) -> tuple[CaptureRunV1 | None, CaptureRunV1 | None]:
    rows = _capture_run_rows(conn, dataset, include_browser=False)
    complete = max(
        (row for row in rows if row["status"] == "success" and row["coverage_complete"] and row["replayed_run_id"] is None),
        key=lambda row: (datetime.fromisoformat(row["observed_at"]), row["id"]),
        default=None,
    )
    latest = max(rows, key=lambda row: (datetime.fromisoformat(response_timestamp(row["started_at"])), row["id"]), default=None)
    return capture_run_v1(complete) if complete else None, capture_run_v1(latest) if latest else None


def observation_v1(row: sqlite3.Row) -> ObservationV1:
    return ObservationV1(
        id=str(row["id"]),
        run_id=str(row["run_id"]),
        item_id=row["item_id"],
        title=row["title"],
        listing_url=row["url"],
        dataset="demo" if row["run_is_demo"] else "market",
        source_name=row["run_source"],
        seller_id=row["seller_id"],
        price_fen=row["price_fen"] if row["price_fen"] is not None else legacy_price_to_fen(row["price"]),
        want_count=row["want_count"],
        view_count=row["view_count"],
        description=row["description"],
        cover_url=row["cover_url"],
        observed_at=response_timestamp(
            row["observed_at"],
            fallback=row["batch_observed_at"] if "batch_observed_at" in row.keys() else None,
        ),
    )


def list_observations_v1(
    db_path: Path, *, run_id: int | None, item_id: str | None, dataset: Dataset | None
) -> list[ObservationV1]:
    with get_connection(db_path) as conn:
        if run_id is not None:
            match = conn.execute("SELECT is_demo FROM collection_runs WHERE id = ?", (run_id,)).fetchone()
            if match is None or (dataset is not None and match["is_demo"] != int(dataset == "demo")):
                raise ApiError(404, "capture_run_not_found", "批次不存在")
        rows = conn.execute(
            """
            SELECT po.*, cr.source AS run_source, cr.is_demo AS run_is_demo,
                COALESCE(cr.observed_at, cr.started_at) AS batch_observed_at
            FROM product_observations po JOIN collection_runs cr ON cr.id = po.run_id
            WHERE ((? IS NOT NULL AND cr.id = ?) OR (? IS NULL AND cr.is_demo = ?))
                AND po.is_demo = cr.is_demo
                AND (? IS NULL OR po.item_id = ?)
            """,
            (run_id, run_id, run_id, int(dataset == "demo"), item_id, item_id),
        ).fetchall()
    observations = [observation_v1(row) for row in rows]
    # Timestamps are normalized to UTC before sorting so offsets and microseconds
    # are handled consistently for both legacy and v1 observations.
    return sorted(observations, key=lambda row: (row.observed_at, int(row.id)), reverse=True)



def model_evidence_rows(
    conn: sqlite3.Connection, *, run_id: int, model_id: int, after_id: int = 0, limit: int = -1,
) -> list[sqlite3.Row]:
    """Read frozen observations for a model in a single batch and dataset."""
    return conn.execute(
        """
        SELECT po.*, cr.source AS run_source, cr.is_demo AS run_is_demo,
            COALESCE(cr.observed_at, cr.started_at) AS batch_observed_at
        FROM run_model_observations rmo
        JOIN collection_runs cr ON cr.id = rmo.run_id
        JOIN product_observations po ON po.id = rmo.observation_id AND po.run_id = cr.id
        WHERE rmo.run_id = ? AND rmo.model_id = ? AND po.is_demo = cr.is_demo AND po.id > ?
        ORDER BY po.id ASC
        LIMIT ?
        """,
        (run_id, model_id, after_id, limit),
    ).fetchall()
