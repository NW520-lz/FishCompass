"""Opportunity board endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request

from app.schemas import OpportunityBoardOut
from app.services.ranking_service import compute_opportunity_board
from app.services.scheduler_service import get_collection_settings

router = APIRouter(tags=["opportunities"])


@router.get("/api/opportunities", response_model=OpportunityBoardOut)
def get_opportunities(
    request: Request,
    run_id: int | None = Query(None),
    category: str = Query(""),
    integrated: str = Query(""),
    q: str = Query(""),
) -> OpportunityBoardOut:
    db_path = request.app.state.settings.db_path
    settings = get_collection_settings(db_path)
    return compute_opportunity_board(
        db_path,
        run_id=run_id,
        category=category,
        integrated=integrated,
        q=q,
        stale_hours=settings.stale_hours,
        next_scheduled_at=settings.next_scheduled_at,
    )
