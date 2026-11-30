"""Ingestion service for writing collection runs, deduplicated products, and historical snapshots."""

from __future__ import annotations

import json
from pathlib import Path

from app.adapters.collector_base import NormalizedSample
from app.db import get_connection, json_loads_list, utc_now_iso
from app.schemas import CollectionRunOut, ImportResultOut, ProductObservationOut, ProductSummaryOut
from app.services.normalization import compute_batch_fingerprint, deduplicate_samples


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
) -> ImportResultOut:
    """Ingest a batch of samples idempotently and update product snapshots."""
    if not samples:
        raise ValueError("样本列表为空，无法入库")

    deduped = deduplicate_samples(samples)
    fingerprint = compute_batch_fingerprint(
        source=source,
        is_demo=is_demo,
        deduped_samples=deduped,
    )
    now = run_at or utc_now_iso()

    with get_connection(db_path) as conn:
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
                started_at, finished_at, total_received, unique_items_count, new_observations_count, error_message
            ) VALUES (?, ?, ?, 'success', ?, ?, ?, ?, ?, ?, NULL)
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
            ),
        )
        run_id = int(cursor.lastrowid)

        for item in deduped:
            obs_time = item.observed_at or now
            kw_json = json.dumps(item.matched_keywords, ensure_ascii=False)

            existing_product = conn.execute(
                "SELECT item_id, first_observed_at, observation_count FROM products WHERE item_id = ?",
                (item.item_id,),
            ).fetchone()
            if existing_product is None:
                conn.execute(
                    """
                    INSERT INTO products (
                        item_id, latest_title, latest_url, latest_seller_id, latest_seller_name,
                        latest_price, latest_want_count, latest_view_count, latest_source, is_demo,
                        first_observed_at, last_observed_at, observation_count
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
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
                        1 if (item.is_demo or is_demo) else 0,
                        obs_time,
                        obs_time,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE products
                    SET latest_title = ?,
                        latest_url = ?,
                        latest_seller_id = ?,
                        latest_seller_name = ?,
                        latest_price = ?,
                        latest_want_count = ?,
                        latest_view_count = ?,
                        latest_source = ?,
                        is_demo = ?,
                        last_observed_at = ?,
                        observation_count = observation_count + 1
                    WHERE item_id = ?
                    """,
                    (
                        item.title,
                        item.url,
                        item.seller_id,
                        item.seller_name,
                        item.price,
                        item.want_count,
                        item.view_count,
                        item.source or source,
                        1 if (item.is_demo or is_demo) else 0,
                        obs_time,
                        item.item_id,
                    ),
                )

            conn.execute(
                """
                INSERT INTO product_observations (
                    run_id, item_id, title, url, seller_id, seller_name,
                    price, want_count, view_count, source, is_demo,
                    matched_keywords_json, observed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    1 if (item.is_demo or is_demo) else 0,
                    kw_json,
                    obs_time,
                ),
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
            "SELECT * FROM collection_runs WHERE status = 'success' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return _row_to_run(row) if row is not None else None


def get_latest_run(db_path: Path) -> CollectionRunOut | None:
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM collection_runs ORDER BY id DESC LIMIT 1"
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
        if run_id is not None:
            rows = conn.execute(
                """
                SELECT p.*, po.title AS run_title, po.url AS run_url, po.seller_id AS run_seller_id,
                       po.seller_name AS run_seller_name, po.price AS run_price,
                       po.want_count AS run_want_count, po.view_count AS run_view_count,
                       po.source AS run_source, po.is_demo AS run_is_demo,
                       po.matched_keywords_json, po.observed_at AS run_observed_at
                FROM product_observations po
                JOIN products p ON p.item_id = po.item_id
                WHERE po.run_id = ?
                ORDER BY po.observed_at DESC, po.id DESC
                """,
                (run_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT p.*,
                       (SELECT po.matched_keywords_json
                        FROM product_observations po
                        WHERE po.item_id = p.item_id
                        ORDER BY po.observed_at DESC, po.id DESC LIMIT 1) AS matched_keywords_json
                FROM products p
                ORDER BY p.last_observed_at DESC, p.item_id ASC
                """
            ).fetchall()

    results: list[ProductSummaryOut] = []
    q_low = q.strip().lower()
    src_low = source.strip().lower()
    for row in rows:
        title = row["run_title"] if run_id is not None else row["latest_title"]
        url = row["run_url"] if run_id is not None else row["latest_url"]
        seller_id = row["run_seller_id"] if run_id is not None else row["latest_seller_id"]
        seller_name = row["run_seller_name"] if run_id is not None else row["latest_seller_name"]
        price = row["run_price"] if run_id is not None else row["latest_price"]
        want_count = row["run_want_count"] if run_id is not None else row["latest_want_count"]
        view_count = row["run_view_count"] if run_id is not None else row["latest_view_count"]
        row_source = row["run_source"] if run_id is not None else row["latest_source"]
        row_demo = bool(row["run_is_demo"] if run_id is not None else row["is_demo"])
        keywords = json_loads_list(row["matched_keywords_json"])

        if q_low:
            haystack = " ".join(
                [row["item_id"], title, seller_id or "", seller_name or "", " ".join(keywords)]
            ).lower()
            if q_low not in haystack:
                continue
        if src_low and src_low not in row_source.lower():
            continue
        if is_demo is not None and row_demo != is_demo:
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
                last_observed_at=row["run_observed_at"] if run_id is not None else row["last_observed_at"],
                observation_count=row["observation_count"],
                matched_keywords=keywords,
            )
        )
    return results


def get_product_history(db_path: Path, item_id: str) -> list[ProductObservationOut]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM product_observations
            WHERE item_id = ?
            ORDER BY observed_at DESC, id DESC
            """,
            (item_id,),
        ).fetchall()
    return [_row_to_observation(row) for row in rows]
