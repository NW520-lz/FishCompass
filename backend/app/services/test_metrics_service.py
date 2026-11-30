"""Published Xianyu listing binding and 7-day comparable test metrics."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

from app.db import get_connection, utc_now_iso
from app.schemas import (
    DailyMetricOut,
    DailyMetricUpsert,
    ListingComparisonRowOut,
    PublishedListingCreate,
    PublishedListingOut,
    PublishedListingUpdate,
)


def _row_to_listing(row) -> PublishedListingOut:
    return PublishedListingOut(
        id=row["id"],
        draft_id=row["draft_id"],
        model_id=row["model_id"],
        model_name=row["model_name"],
        xianyu_url=row["xianyu_url"],
        draft_title_snapshot=row["draft_title_snapshot"],
        draft_version_snapshot=row["draft_version_snapshot"],
        published_at=row["published_at"],
        status=row["status"],
        notes=row["notes"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def list_published_listings(db_path: Path, *, model_id: int | None = None) -> list[PublishedListingOut]:
    with get_connection(db_path) as conn:
        if model_id is not None:
            rows = conn.execute(
                """
                SELECT pl.*, m.name AS model_name
                FROM published_listings pl
                JOIN monitored_models m ON m.id = pl.model_id
                WHERE pl.model_id = ?
                ORDER BY pl.published_at DESC, pl.id DESC
                """,
                (model_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT pl.*, m.name AS model_name
                FROM published_listings pl
                JOIN monitored_models m ON m.id = pl.model_id
                ORDER BY pl.published_at DESC, pl.id DESC
                """
            ).fetchall()
    return [_row_to_listing(r) for r in rows]


def get_listing_by_id(db_path: Path, listing_id: int) -> PublishedListingOut | None:
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT pl.*, m.name AS model_name
            FROM published_listings pl
            JOIN monitored_models m ON m.id = pl.model_id
            WHERE pl.id = ?
            """,
            (listing_id,),
        ).fetchone()
    return _row_to_listing(row) if row is not None else None


def create_published_listing(db_path: Path, payload: PublishedListingCreate) -> PublishedListingOut:
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        draft_row = conn.execute(
            "SELECT id, model_id, title, version_label FROM listing_drafts WHERE id = ?",
            (payload.draft_id,),
        ).fetchone()
        if draft_row is None:
            raise LookupError(f"草稿 #{payload.draft_id} 不存在")

        date.fromisoformat(payload.published_at)

        cursor = conn.execute(
            """
            INSERT INTO published_listings (
                draft_id, model_id, xianyu_url, draft_title_snapshot, draft_version_snapshot,
                published_at, status, notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                draft_row["id"],
                draft_row["model_id"],
                payload.xianyu_url,
                draft_row["title"],
                draft_row["version_label"],
                payload.published_at,
                payload.status,
                payload.notes.strip(),
                now,
                now,
            ),
        )
        conn.execute(
            "UPDATE listing_drafts SET status = 'published', updated_at = ? WHERE id = ?",
            (now, draft_row["id"]),
        )
        listing_id = int(cursor.lastrowid)

    created = get_listing_by_id(db_path, listing_id)
    assert created is not None
    return created


def update_published_listing(
    db_path: Path, listing_id: int, payload: PublishedListingUpdate
) -> PublishedListingOut | None:
    existing = get_listing_by_id(db_path, listing_id)
    if existing is None:
        return None
    date.fromisoformat(payload.published_at)
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE published_listings
            SET xianyu_url = ?, published_at = ?, status = ?, notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (payload.xianyu_url, payload.published_at, payload.status, payload.notes.strip(), now, listing_id),
        )
    return get_listing_by_id(db_path, listing_id)


def delete_published_listing(db_path: Path, listing_id: int) -> bool:
    with get_connection(db_path) as conn:
        cur = conn.execute("DELETE FROM published_listings WHERE id = ?", (listing_id,))
        return cur.rowcount > 0


def upsert_daily_metric(
    db_path: Path,
    listing_id: int,
    record_date: str,
    payload: DailyMetricUpsert,
) -> DailyMetricOut:
    listing = get_listing_by_id(db_path, listing_id)
    if listing is None:
        raise LookupError(f"上架记录 #{listing_id} 不存在")

    pub_date = date.fromisoformat(listing.published_at)
    rec_date = date.fromisoformat(record_date)
    if rec_date < pub_date:
        raise ValueError("记录日期不能早于上架日期")

    day_index = (rec_date - pub_date).days + 1
    now = utc_now_iso()

    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO test_metrics_daily (
                listing_id, record_date, views, wants, valid_inquiries, notes, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(listing_id, record_date) DO UPDATE SET
                views = excluded.views,
                wants = excluded.wants,
                valid_inquiries = excluded.valid_inquiries,
                notes = excluded.notes,
                updated_at = excluded.updated_at
            """,
            (
                listing_id,
                record_date,
                payload.views,
                payload.wants,
                payload.valid_inquiries,
                payload.notes.strip(),
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM test_metrics_daily WHERE listing_id = ? AND record_date = ?",
            (listing_id, record_date),
        ).fetchone()

    return DailyMetricOut(
        id=row["id"],
        listing_id=row["listing_id"],
        record_date=row["record_date"],
        day_index=day_index,
        views=row["views"],
        wants=row["wants"],
        valid_inquiries=row["valid_inquiries"],
        notes=row["notes"],
        updated_at=row["updated_at"],
    )


def list_daily_metrics(db_path: Path, listing_id: int) -> list[DailyMetricOut]:
    listing = get_listing_by_id(db_path, listing_id)
    if listing is None:
        raise LookupError(f"上架记录 #{listing_id} 不存在")
    pub_date = date.fromisoformat(listing.published_at)

    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM test_metrics_daily WHERE listing_id = ? ORDER BY record_date ASC",
            (listing_id,),
        ).fetchall()

    return [
        DailyMetricOut(
            id=r["id"],
            listing_id=r["listing_id"],
            record_date=r["record_date"],
            day_index=(date.fromisoformat(r["record_date"]) - pub_date).days + 1,
            views=r["views"],
            wants=r["wants"],
            valid_inquiries=r["valid_inquiries"],
            notes=r["notes"],
            updated_at=r["updated_at"],
        )
        for r in rows
    ]


def compare_listings_7d(
    db_path: Path,
    *,
    model_id: int | None = None,
    as_of_date: date | None = None,
) -> list[ListingComparisonRowOut]:
    """Compare published listings across the standardized first 7 days (Day 1..7), prioritizing valid_inquiries."""
    listings = list_published_listings(db_path, model_id=model_id)
    ref_date = as_of_date or datetime.now().date()
    rows_out: list[ListingComparisonRowOut] = []

    for listing in listings:
        pub_date = date.fromisoformat(listing.published_at)
        window_end = pub_date + timedelta(days=6)
        elapsed_days_7d = min(7, max(0, (ref_date - pub_date).days + 1))
        metrics = list_daily_metrics(db_path, listing.id)

        window_metrics = [
            m
            for m in metrics
            if pub_date <= date.fromisoformat(m.record_date) <= window_end
        ]

        recorded_inquiries = [m.valid_inquiries for m in window_metrics if m.valid_inquiries is not None]
        recorded_wants = [m.wants for m in window_metrics if m.wants is not None]
        recorded_views = [m.views for m in window_metrics if m.views is not None]

        # Strict null vs 0: None means unrecorded, 0 means explicitly recorded zero
        valid_inquiries_7d = sum(recorded_inquiries) if recorded_inquiries else None
        wants_7d = sum(recorded_wants) if recorded_wants else None
        views_7d = sum(recorded_views) if recorded_views else None

        recorded_days_7d = sum(
            1
            for m in window_metrics
            if m.valid_inquiries is not None or m.wants is not None or m.views is not None
        )

        rows_out.append(
            ListingComparisonRowOut(
                listing=listing,
                elapsed_days_7d=elapsed_days_7d,
                recorded_days_7d=recorded_days_7d,
                window_complete=elapsed_days_7d >= 7,
                views_7d=views_7d,
                wants_7d=wants_7d,
                valid_inquiries_7d=valid_inquiries_7d,
                latest_record_date=metrics[-1].record_date if metrics else None,
                daily_metrics=metrics,
            )
        )

    rows_out.sort(
        key=lambda r: (
            r.valid_inquiries_7d is None,
            -(r.valid_inquiries_7d or 0),
            r.wants_7d is None,
            -(r.wants_7d or 0),
            r.listing.published_at,
        )
    )
    return rows_out
