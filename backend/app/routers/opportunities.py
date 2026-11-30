"""Opportunity board endpoint."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.api_errors import ApiError
from app.db import get_connection
from app.schemas import Dataset, EvidencePageV1, OpportunityBoardOut, OpportunityBoardV1
from app.services.ingestion_service import (
    model_evidence_rows,
    observation_v1,
    select_board_runs,
)
from app.services.matching_service import model_id_number
from app.services.ranking_service import (
    compute_opportunity_board,
    compute_opportunity_board_v1,
)
from app.services.scheduler_service import get_collection_settings

router = APIRouter(tags=["opportunities"])
v1_router = APIRouter(tags=["opportunities"])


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


@v1_router.get("/opportunities")
def get_opportunities_v1(request: Request, dataset: Dataset = "market") -> OpportunityBoardV1:
    return compute_opportunity_board_v1(request.app.state.settings.db_path, dataset)


@v1_router.get("/opportunities/{model_id}/evidence")
def get_model_evidence(
    request: Request,
    model_id: str,
    run_id: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
    dataset: Dataset | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[int, Query(ge=1, lt=2**63)] | None = None,
) -> EvidencePageV1:
    model_number = model_id_number(model_id)
    run_number: int | None = None
    if run_id is not None:
        if not run_id.isascii() or not run_id.isdecimal() or not 0 < int(run_id) < 2**63:
            raise ApiError(404, "capture_run_not_found", "批次不存在")
        run_number = int(run_id)

    with get_connection(request.app.state.settings.db_path) as conn:
        conn.execute("BEGIN")
        if conn.execute("SELECT 1 FROM monitored_models WHERE id = ?", (model_number,)).fetchone() is None:
            raise ApiError(404, "model_not_found", "模型不存在")
        if run_number is not None:
            run_row = conn.execute("SELECT is_demo FROM collection_runs WHERE id = ?", (run_number,)).fetchone()
            if run_row is None or (dataset is not None and run_row["is_demo"] != int(dataset == "demo")):
                raise ApiError(404, "capture_run_not_found", "批次不存在")
        else:
            latest_run, _ = select_board_runs(conn, dataset or "market")
            if latest_run is None:
                return EvidencePageV1(items=[], next_cursor=None)
            run_number = int(latest_run.id)
        rows = model_evidence_rows(conn, run_id=run_number, model_id=model_number, after_id=cursor or 0, limit=limit + 1)
    items = [observation_v1(row) for row in rows[:limit]]
    return EvidencePageV1(items=items, next_cursor=items[-1].id if len(rows) > limit else None)
