"""Ingest browser samples and rank public listings using measured demand."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import parse_qs, urlsplit

from pydantic import BaseModel, Field, StringConstraints

from app.adapters.collector_base import NormalizedSample
from app.adapters.product_urls import validate_product_url
from app.api_errors import ApiError
from app.db import get_connection
from app.services.ingestion_service import BROWSER_MARKET, BatchMetadata, ingest_samples
from app.services.matching_service import snapshot_model_directory
from app.services.normalization import normalize_term
from app.services.test_metrics_service import publication_item_ids

HOSTS = {"goofish.com", "www.goofish.com", "m.goofish.com"}
SellerId = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_=-]{1,128}$")]
ItemId = Annotated[str, StringConstraints(pattern=r"^[1-9][0-9]{0,31}$")]
Count = Annotated[int, Field(strict=True, ge=0, le=10**12)]
Url = Annotated[str, StringConstraints(min_length=1, max_length=2048)]


class BrowserItem(BaseModel):
    item_id: ItemId
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=250)]
    seller_id: SellerId | None = None
    price_fen: Count | None = None
    want_count: Count | None = None
    view_count: Count | None = None


class BrowserSample(BaseModel):
    page_url: Url
    observed_at: datetime
    items: list[BrowserItem] = Field(min_length=1, max_length=120)


def browser_source(url: str) -> tuple[str, str]:
    try:
        validate_product_url(url, "page_url")
        page = urlsplit(url)
        if page.scheme != "https" or page.hostname not in HOSTS or page.port not in (None, 443):
            raise ValueError
        params = parse_qs(page.query)
        path = page.path.rstrip("/")
        if path == "/search":
            keywords = params.get("q", [])
            if len(keywords) == 1 and 0 < len(normalize_term(keywords[0])) <= 100:
                return "browser-search", normalize_term(keywords[0])
        if path in {"/personal", "/seller"}:
            sellers = params.get("userId", [])
            if len(sellers) == 1 and 0 < len(sellers[0]) <= 128 and all(
                c.isascii() and (c.isalnum() or c in "_=-") for c in sellers[0]
            ):
                return "browser-seller", sellers[0]
    except ValueError:
        pass
    raise ApiError(422, "invalid_browser_source", "请使用闲鱼关键词搜索页或带 userId 的公开卖家主页")


def save_browser_sample(db_path: Path, payload: BrowserSample) -> dict:
    kind, key = browser_source(payload.page_url)
    if payload.observed_at.tzinfo is None or payload.observed_at > datetime.now(UTC) + timedelta(minutes=5):
        raise ApiError(422, "invalid_observed_at", "采样时间需要时区，且不能晚于当前时间五分钟以上")
    observed_at = payload.observed_at.astimezone(UTC).isoformat()
    source = f"{kind}:{key}"
    keyword = key if kind == "browser-search" else None
    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        own_items = publication_item_ids(conn)
        samples = [
            NormalizedSample(
                item_id=item.item_id,
                title=item.title,
                url=f"https://www.goofish.com/item?id={item.item_id}",
                seller_id=key if kind == "browser-seller" else item.seller_id,
                price_fen=item.price_fen,
                price=None if item.price_fen is None else item.price_fen / 100,
                want_count=item.want_count,
                view_count=item.view_count,
                source=source,
                observed_at=observed_at,
                matched_keywords=[keyword] if keyword else [],
            )
            for item in payload.items
            if item.item_id not in own_items and (kind != "browser-seller" or item.seller_id in (None, key))
        ]
        if not samples:
            return {"run_id": None, "item_count": 0, "duplicate": False}
        result = ingest_samples(
            db_path, samples=samples, trigger_type=BROWSER_MARKET, source=source, is_demo=False,
            batch=BatchMetadata(
                observed_at=observed_at,
                covered_keywords=[keyword] if keyword else [],
                model_snapshot=snapshot_model_directory(conn),
            ),
            connection=conn,
        )
    assert result.run is not None
    return {
        "run_id": str(result.run.id), "item_count": result.unique_items_count, "duplicate": result.duplicate_skipped,
    }


def _want_change(latest: dict, history: list[dict], now: datetime) -> int | None:
    measured_at = datetime.fromisoformat(latest["observed_at"])
    if measured_at < now - timedelta(hours=24):
        return None
    baseline = None
    ceiling = latest["want_count"]
    for row in history:
        age = measured_at - datetime.fromisoformat(row["observed_at"])
        if age > timedelta(hours=24):
            break
        value = row["want_count"]
        if value is None:
            continue
        if value > ceiling:
            return None
        ceiling = value
        if age >= timedelta(hours=1):
            baseline = value
    return None if baseline is None else latest["want_count"] - baseline


def browser_market_board(
    db_path: Path, *, source: str | None, sort: Literal["trending", "popular", "new"], limit: int,
    offset: int = 0,
) -> dict:
    now = datetime.now(UTC)
    cutoff = (now - timedelta(days=7)).isoformat()
    with get_connection(db_path) as conn:
        conn.execute("BEGIN")
        own_items = publication_item_ids(conn)
        sources = conn.execute(
            """SELECT source, MAX(observed_at) AS observed_at FROM collection_runs
               WHERE trigger_type = ? AND observed_at >= ?
               GROUP BY source ORDER BY observed_at DESC, source""",
            (BROWSER_MARKET, cutoff),
        ).fetchall()
        rows = conn.execute(
            """WITH candidates AS (
                   SELECT DISTINCT po.item_id FROM product_observations po
                   JOIN collection_runs s ON s.id = po.run_id
                   WHERE s.trigger_type = ? AND s.observed_at >= ? AND (? IS NULL OR s.source = ?)
               )
               SELECT po.*, cr.source AS sample_source,
                   (SELECT MIN(prior.observed_at)
                    FROM product_observations prior JOIN collection_runs origin ON origin.id = prior.run_id
                    WHERE prior.item_id = po.item_id AND origin.trigger_type = ?) AS first_seen_at
               FROM candidates c JOIN product_observations po ON po.item_id = c.item_id
               JOIN collection_runs cr ON cr.id = po.run_id
               WHERE cr.trigger_type = ? AND po.observed_at >= ?
               ORDER BY po.item_id, po.observed_at DESC, po.id DESC""",
            (BROWSER_MARKET, cutoff, source, source, BROWSER_MARKET, BROWSER_MARKET, cutoff),
        ).fetchall()
        history: dict[str, list[dict]] = {}
        for row in rows:
            if row["item_id"] not in own_items:
                history.setdefault(row["item_id"], []).append(dict(row))

        items = []
        for observations in history.values():
            latest = observations[0]
            wants = next((row for row in observations if row["want_count"] is not None), None)
            price = next((row for row in observations if row["price_fen"] is not None), None)
            views = next((row for row in observations if row["view_count"] is not None), None)
            delta = _want_change(wants, observations, now) if wants is not None else None
            evidence = wants or latest
            items.append({
                "item_id": latest["item_id"], "title": latest["title"], "listing_url": latest["url"],
                "seller_id": next((row["seller_id"] for row in observations if row["seller_id"]), None),
                "price_fen": price["price_fen"] if price else None,
                "price_observed_at": price["observed_at"] if price else None,
                "view_count": views["view_count"] if views else None,
                "view_observed_at": views["observed_at"] if views else None,
                "want_count": evidence["want_count"], "want_observed_at": wants["observed_at"] if wants else None,
                "want_delta_24h": delta, "observed_at": latest["observed_at"],
                "first_seen_at": latest["first_seen_at"],
                "scope": evidence["sample_source"], "evidence_run_id": str(evidence["run_id"]),
            })
        if sort == "new":
            items.sort(key=lambda item: item["first_seen_at"], reverse=True)
        else:
            items.sort(key=lambda item: (
                (item["want_delta_24h"] or 0) if sort == "trending" else 0,
                item["want_count"] if item["want_count"] is not None else -1,
                item["observed_at"],
            ), reverse=True)
        coverage = {
            "total": len(items),
            "priced": sum(item["price_fen"] is not None for item in items),
            "with_wants": sum(item["want_count"] is not None for item in items),
            "with_views": sum(item["view_count"] is not None for item in items),
            "with_seller": sum(item["seller_id"] is not None for item in items),
        }
        items = items[offset:offset + limit]
        for item in items:
            models = conn.execute(
                """SELECT m.id, m.name FROM run_model_observations r
                   JOIN monitored_models m ON m.id = r.model_id
                   JOIN product_observations po ON po.id = r.observation_id
                   WHERE r.run_id = ? AND po.item_id = ? ORDER BY m.name, m.id""",
                (item["evidence_run_id"], item["item_id"]),
            ).fetchall()
            item["models"] = [{"id": str(row["id"]), "name": row["name"]} for row in models]
    return {"items": items, "sources": [dict(row) for row in sources], "sort": sort, "coverage": coverage}
