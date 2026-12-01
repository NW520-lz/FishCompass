"""Published Xianyu listing binding and 7-day comparable test metrics."""

from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlsplit
from zoneinfo import ZoneInfo

from app.api_errors import ApiError, utc_timestamp
from app.services.draft_service import get_draft_revision
from app.services.jobs_service import request_fingerprint
from pathlib import Path

from app.db import get_connection, utc_now_iso
from app.schemas import (
    DailyResultUpsertV1,
    DailyResultV1,
    DailyResultsV1,
    PublicationCreateV1,
    PublicationV1,
    TrafficComparisonV1,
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
        published_at=_publication_date(row).isoformat(),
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
        conn.execute("BEGIN IMMEDIATE")
        item_id = _xianyu_item_id(payload.xianyu_url)
        if item_id and _publication_by_item(conn, item_id):
            raise ValueError("这个闲鱼商品已经登记")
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
    date.fromisoformat(payload.published_at)
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT * FROM published_listings WHERE id = ?", (listing_id,)).fetchone()
        if existing is None:
            return None
        published_at = payload.published_at
        if existing["draft_revision_id"] is not None:
            if payload.xianyu_url != existing["xianyu_url"] or published_at != _publication_date(existing).isoformat():
                raise ValueError("已绑定草稿修订的上架链接和日期不可修改")
            published_at = existing["published_at"]
        else:
            item_id = _xianyu_item_id(payload.xianyu_url)
            if item_id and item_id != _xianyu_item_id(existing["xianyu_url"]) and _publication_by_item(conn, item_id):
                raise ValueError("这个闲鱼商品已经登记")
        conn.execute(
            """
            UPDATE published_listings
            SET xianyu_url = ?, published_at = ?, status = ?, notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (payload.xianyu_url, published_at, payload.status, payload.notes.strip(), now, listing_id),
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
    rec_date = date.fromisoformat(record_date)
    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            listing = _publication_row(conn, listing_id)
        except ApiError as exc:
            raise LookupError(f"上架记录 #{listing_id} 不存在") from exc
        pub_date = _publication_date(listing)
        if rec_date < pub_date:
            raise ValueError("记录日期不能早于上架日期")
        row = _write_daily_row(
            conn, listing_id, rec_date, payload.views, payload.wants, payload.valid_inquiries,
            notes=payload.notes.strip(),
        )
    day_index = (rec_date - pub_date).days + 1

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
        rows = _daily_rows(conn, listing_id)

    return [
        DailyMetricOut(
            id=r["id"],
            listing_id=r["listing_id"],
            record_date=day.isoformat(),
            day_index=(day - pub_date).days + 1,
            views=r["views"],
            wants=r["wants"],
            valid_inquiries=r["valid_inquiries"],
            notes=r["notes"],
            updated_at=r["updated_at"],
        )
        for day, r in sorted(rows.items())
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


_PUBLICATION_SELECT = """
    SELECT p.*, m.name AS model_name
    FROM published_listings p JOIN monitored_models m ON m.id = p.model_id
"""
_XIANYU_DETAILS = {
    "goofish.com": {"/item"},
    "www.goofish.com": {"/item"},
    "m.goofish.com": {"/item"},
    "2.taobao.com": {"/item.htm", "/item"},
}


def _xianyu_item_id(url: str) -> str | None:
    try:
        parts = urlsplit(url)
        if (
            parts.scheme not in {"http", "https"}
            or parts.netloc.lower() not in _XIANYU_DETAILS
            or parts.path.rstrip("/") not in _XIANYU_DETAILS[parts.netloc.lower()]
        ):
            return None
        values = {value for key, value in parse_qsl(parts.query, keep_blank_values=True) if key in {"id", "itemId"}}
    except ValueError:
        return None
    if len(values) != 1:
        return None
    value = values.pop()
    if not re.fullmatch(r"[0-9]{1,32}", value):
        return None
    return value.lstrip("0") or None


def publication_item_ids(conn: sqlite3.Connection) -> set[str]:
    return {
        item_id
        for row in conn.execute("SELECT item_id, xianyu_url FROM published_listings")
        if (item_id := row["item_id"] or _xianyu_item_id(row["xianyu_url"])) is not None
    }


def _publication_date(row: sqlite3.Row) -> date:
    if row["publication_timezone"] is None:
        return date.fromisoformat(row["published_at"])
    stamp = datetime.fromisoformat(row["published_at"])
    return stamp.astimezone(ZoneInfo(row["publication_timezone"])).date()


def _publication_v1(row: sqlite3.Row) -> PublicationV1:
    return PublicationV1(
        id=str(row["id"]),
        draft_id=str(row["draft_id"]),
        draft_revision_id=row["draft_revision_id"],
        model_id=str(row["model_id"]),
        model_name=row["model_name"],
        item_id=row["item_id"] or _xianyu_item_id(row["xianyu_url"]),
        listing_url=row["xianyu_url"],
        draft_title_snapshot=row["draft_title_snapshot"],
        draft_version_snapshot=row["draft_version_snapshot"],
        published_at=row["published_at"] if row["publication_timezone"] else None,
        published_date=_publication_date(row),
        timezone=row["publication_timezone"],
        legacy_snapshot_limited=row["draft_revision_id"] is None,
        status=row["status"],
    )


def _publication_row(conn: sqlite3.Connection, publication_id: str | int) -> sqlite3.Row:
    row = conn.execute(_PUBLICATION_SELECT + " WHERE p.id = ?", (publication_id,)).fetchone()
    if row is None:
        raise ApiError(404, "publication_not_found", "上架记录不存在")
    return row


def _publication_by_item(conn: sqlite3.Connection, item_id: str) -> sqlite3.Row | None:
    row = conn.execute(_PUBLICATION_SELECT + " WHERE p.item_id = ?", (item_id,)).fetchone()
    if row is not None:
        return row
    legacy = conn.execute(_PUBLICATION_SELECT + " WHERE p.item_id IS NULL ORDER BY p.id")
    return next((row for row in legacy if _xianyu_item_id(row["xianyu_url"]) == item_id), None)


def list_publications(db_path: Path) -> list[PublicationV1]:
    with get_connection(db_path) as conn:
        items = [_publication_v1(row) for row in conn.execute(_PUBLICATION_SELECT)]
    return sorted(items, key=lambda row: (row.published_date, int(row.id)), reverse=True)


def register_publication(
    db_path: Path, payload: PublicationCreateV1, *, idempotency_key: str | None
) -> PublicationV1:
    fingerprint = request_fingerprint(payload.model_dump())
    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if idempotency_key is not None:
            replay = conn.execute(
                "SELECT fingerprint, response_json FROM publication_idempotency WHERE key = ?", (idempotency_key,)
            ).fetchone()
            if replay is not None:
                if replay["fingerprint"] != fingerprint:
                    raise ApiError(409, "idempotency_conflict", "幂等键已用于不同请求")
                return PublicationV1.model_validate_json(replay["response_json"])

        item_id = _xianyu_item_id(payload.listing_url)
        if item_id is None:
            raise ApiError(422, "validation_error", "请检查请求字段", {"listing_url": "请填写可识别商品标识的闲鱼详情链接"})
        try:
            published_at = utc_timestamp(payload.published_at)
        except ValueError as exc:
            raise ApiError(422, "validation_error", "请检查请求字段", {"published_at": str(exc)}) from exc

        revision = get_draft_revision(conn, payload.draft_revision_id)
        existing = _publication_by_item(conn, item_id)
        if existing is not None:
            if existing["draft_revision_id"] != revision["id"] or existing["published_at"] != published_at:
                raise ApiError(409, "publication_item_conflict", "这个闲鱼商品已经登记")
            publication = _publication_v1(existing)
        else:
            timezone_name = conn.execute("SELECT timezone FROM capture_schedule WHERE id = 1").fetchone()["timezone"]
            try:
                local_date = datetime.fromisoformat(published_at).astimezone(ZoneInfo(timezone_name)).date()
                local_date + timedelta(days=6)
            except OverflowError as exc:
                raise ApiError(422, "validation_error", "请检查请求字段", {"published_at": "发布时间超出可计算范围"}) from exc
            now = utc_now_iso()
            cursor = conn.execute(
                """
                INSERT INTO published_listings (
                    draft_id, model_id, xianyu_url, draft_title_snapshot, draft_version_snapshot,
                    published_at, created_at, updated_at, draft_revision_id, item_id, publication_timezone
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    revision["draft_id"], revision["model_id"], payload.listing_url, revision["title"],
                    revision["version_label"], published_at, now, now, revision["id"], item_id, timezone_name,
                ),
            )
            conn.execute(
                "UPDATE listing_drafts SET status = 'published', updated_at = ? WHERE id = ?",
                (now, revision["draft_id"]),
            )
            publication = _publication_v1(_publication_row(conn, cursor.lastrowid))

        if idempotency_key is not None:
            conn.execute(
                "INSERT INTO publication_idempotency VALUES (?, ?, ?, ?)",
                (idempotency_key, fingerprint, publication.id, publication.model_dump_json()),
            )
        return publication


def _stored_daily_rows(conn: sqlite3.Connection, listing_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT * FROM test_metrics_daily WHERE listing_id = ? AND superseded = 0
        ORDER BY updated_at DESC, id DESC
        """,
        (listing_id,),
    ).fetchall()


def _daily_rows(conn: sqlite3.Connection, listing_id: int) -> dict[date, sqlite3.Row]:
    days: dict[date, sqlite3.Row] = {}
    for row in _stored_daily_rows(conn, listing_id):
        days.setdefault(date.fromisoformat(row["record_date"]), row)
    return days


def _write_daily_row(
    conn: sqlite3.Connection, listing_id: int, day: date,
    views: int | None, wants: int | None, inquiries: int | None, *, notes: str | None = None,
) -> sqlite3.Row:
    canonical = day.isoformat()
    same_day = [
        row for row in _stored_daily_rows(conn, listing_id)
        if date.fromisoformat(row["record_date"]) == day
    ]
    if notes is None:
        notes = same_day[0]["notes"] if same_day else ""
    conn.executemany(
        "UPDATE test_metrics_daily SET superseded = 1 WHERE id = ?",
        [(row["id"],) for row in same_day if row["record_date"] != canonical],
    )
    return conn.execute(
        """
        INSERT INTO test_metrics_daily (listing_id, record_date, views, wants, valid_inquiries, notes, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(listing_id, record_date) DO UPDATE SET
            views = excluded.views,
            wants = excluded.wants,
            valid_inquiries = excluded.valid_inquiries,
            notes = excluded.notes,
            updated_at = excluded.updated_at
        RETURNING *
        """,
        (listing_id, canonical, views, wants, inquiries, notes, utc_now_iso()),
    ).fetchone()


def _daily_result_v1(row: sqlite3.Row) -> DailyResultV1:
    return DailyResultV1(
        publication_id=str(row["listing_id"]),
        date=date.fromisoformat(row["record_date"]),
        views=row["views"],
        wants=row["wants"],
        new_qualified_buyers=row["valid_inquiries"],
    )


def list_daily_results(db_path: Path, publication_id: str) -> DailyResultsV1:
    with get_connection(db_path) as conn:
        conn.execute("BEGIN")
        publication = _publication_row(conn, publication_id)
        rows = _daily_rows(conn, publication["id"])
        return DailyResultsV1(
            publication_id=str(publication["id"]),
            published_date=_publication_date(publication),
            timezone=publication["publication_timezone"],
            items=[_daily_result_v1(rows[day]) for day in sorted(rows)],
        )


def save_daily_result(
    db_path: Path, publication_id: str, day: date, payload: DailyResultUpsertV1
) -> DailyResultV1:
    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        publication = _publication_row(conn, publication_id)
        if day < _publication_date(publication):
            raise ApiError(422, "validation_error", "请检查请求字段", {"date": "记录日期不能早于上架日期"})
        row = _write_daily_row(
            conn, publication["id"], day, payload.views, payload.wants, payload.new_qualified_buyers,
        )
        return _daily_result_v1(row)


def compare_publications(db_path: Path, publication_ids: list[str]) -> list[TrafficComparisonV1]:
    now = datetime.now(timezone.utc)
    results = []
    with get_connection(db_path) as conn:
        conn.execute("BEGIN")
        seen = set()
        for publication_id in publication_ids:
            publication = _publication_row(conn, publication_id)
            if publication["id"] in seen:
                continue
            seen.add(publication["id"])
            start = _publication_date(publication)
            end = min(start.toordinal() + 6, date.max.toordinal())
            end = date.fromordinal(end)
            # Legacy records contain an unzoned calendar date; use the prototype's default clock.
            today = now.astimezone(ZoneInfo(publication["publication_timezone"] or "Asia/Shanghai")).date()
            daily = _daily_rows(conn, publication["id"])
            rows = [daily[day] for day in sorted(daily, reverse=True) if start <= day <= end]
            inquiries = [row["valid_inquiries"] for row in rows if row["valid_inquiries"] is not None]
            results.append(TrafficComparisonV1(
                publication_id=str(publication["id"]),
                window_start_date=start,
                window_end_date=end,
                qualified_inquiries=sum(inquiries) if inquiries else None,
                inquiry_days_observed=len(inquiries),
                days_elapsed=min(7, max(0, (today - start).days + 1)),
                latest_views=next((row["views"] for row in rows if row["views"] is not None), None),
                latest_wants=next((row["wants"] for row in rows if row["wants"] is not None), None),
            ))
    return results
