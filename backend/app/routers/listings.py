"""Published Xianyu listing binding and 7-day daily test-metric endpoints."""

from __future__ import annotations

from datetime import date
from fastapi import APIRouter, HTTPException, Query, Request

from app.schemas import (
    DailyMetricOut,
    DailyMetricUpsert,
    ListingComparisonRowOut,
    PublishedListingCreate,
    PublishedListingOut,
    PublishedListingUpdate,
)
from app.services.test_metrics_service import (
    compare_listings_7d,
    create_published_listing,
    delete_published_listing,
    list_daily_metrics,
    list_published_listings,
    update_published_listing,
    upsert_daily_metric,
)

router = APIRouter(tags=["listings"])


@router.get("/api/listings", response_model=list[PublishedListingOut])
def get_listings(request: Request, model_id: int | None = Query(None)) -> list[PublishedListingOut]:
    return list_published_listings(request.app.state.settings.db_path, model_id=model_id)


@router.post("/api/listings", response_model=PublishedListingOut, status_code=201)
def post_listing(request: Request, payload: PublishedListingCreate) -> PublishedListingOut:
    try:
        return create_published_listing(request.app.state.settings.db_path, payload)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.put("/api/listings/{listing_id}", response_model=PublishedListingOut)
def put_listing(
    request: Request, listing_id: int, payload: PublishedListingUpdate
) -> PublishedListingOut:
    try:
        updated = update_published_listing(request.app.state.settings.db_path, listing_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="上架链接记录不存在")
    return updated


@router.delete("/api/listings/{listing_id}")
def remove_listing(request: Request, listing_id: int) -> dict[str, bool]:
    deleted = delete_published_listing(request.app.state.settings.db_path, listing_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="上架链接记录不存在")
    return {"deleted": True}


@router.get("/api/listings/compare", response_model=list[ListingComparisonRowOut])
def get_listings_compare(
    request: Request,
    model_id: int | None = Query(None),
    as_of: str | None = Query(None),
) -> list[ListingComparisonRowOut]:
    try:
        ref_date = date.fromisoformat(as_of) if as_of else None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="as_of 日期格式应为 YYYY-MM-DD") from exc
    return compare_listings_7d(
        request.app.state.settings.db_path,
        model_id=model_id,
        as_of_date=ref_date,
    )


@router.get("/api/listings/{listing_id}/metrics", response_model=list[DailyMetricOut])
def get_listing_metrics(request: Request, listing_id: int) -> list[DailyMetricOut]:
    try:
        return list_daily_metrics(request.app.state.settings.db_path, listing_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/api/listings/{listing_id}/metrics/{record_date}", response_model=DailyMetricOut)
def put_listing_metric(
    request: Request,
    listing_id: int,
    record_date: str,
    payload: DailyMetricUpsert,
) -> DailyMetricOut:
    try:
        return upsert_daily_metric(
            request.app.state.settings.db_path,
            listing_id,
            record_date,
            payload,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
