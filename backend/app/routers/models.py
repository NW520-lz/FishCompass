"""Monitored models, aliases, keywords, and capability readiness endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from app.api_errors import ApiError
from app.db import get_connection
from app.schemas import (
    ModelCreate, ModelCreateV1, ModelOfferV1, ModelOut, ModelOutV1, ModelPatchV1, ModelReadinessOut,
    ModelSamplesOut, ModelUpdate,
)
from app.services.draft_service import current_offer, get_offer, offer_missing, save_offer
from app.services.ingestion_service import get_latest_success_run, get_run_by_id
from app.services.matching_service import (
    create_model,
    delete_model,
    get_model_by_id,
    get_run_observations,
    list_models,
    match_observations_to_model,
    model_out_v1,
    model_id_number,
    row_to_model,
    update_model,
)
from app.services.ranking_service import extract_competitor_insights

router = APIRouter(tags=["models"])
v1_router = APIRouter(tags=["models"])


@router.get("/api/models", response_model=list[ModelOut])
def get_models(request: Request) -> list[ModelOut]:
    return list_models(request.app.state.settings.db_path)


@router.post("/api/models", response_model=ModelOut, status_code=201)
def post_model(request: Request, payload: ModelCreate) -> ModelOut:
    try:
        return create_model(request.app.state.settings.db_path, payload)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/api/models/{model_id}", response_model=ModelOut)
def put_model(request: Request, model_id: int, payload: ModelUpdate) -> ModelOut:
    try:
        updated = update_model(request.app.state.settings.db_path, model_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="模型不存在")
    return updated


@router.delete("/api/models/{model_id}")
def remove_model(request: Request, model_id: int) -> dict[str, bool]:
    try:
        deleted = delete_model(request.app.state.settings.db_path, model_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="模型不存在")
    return {"deleted": True}


@router.get("/api/models/{model_id}/readiness", response_model=ModelReadinessOut)
def get_readiness(request: Request, model_id: int) -> ModelReadinessOut:
    model = get_model_by_id(request.app.state.settings.db_path, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="模型不存在")
    return model.readiness


@router.get("/api/models/{model_id}/samples", response_model=ModelSamplesOut)
def get_model_samples(
    request: Request,
    model_id: int,
    run_id: int | None = Query(None),
) -> ModelSamplesOut:
    db_path = request.app.state.settings.db_path
    model = get_model_by_id(db_path, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="模型不存在")
    run = get_run_by_id(db_path, run_id) if run_id is not None else get_latest_success_run(db_path)
    observations = get_run_observations(db_path, run.id) if run is not None else []
    matched = match_observations_to_model(observations, model)
    insights = extract_competitor_insights(matched)
    return ModelSamplesOut(model=model, run=run, samples=matched, insights=insights)



@v1_router.get("/models")
def list_directory(request: Request) -> dict[str, list[ModelOutV1]]:
    with get_connection(request.app.state.settings.db_path) as conn:
        conn.execute("BEGIN")
        items = []
        for row in conn.execute("SELECT * FROM monitored_models ORDER BY id"):
            offer = current_offer(conn, row["id"])
            complete = offer is not None and not offer_missing(ModelOfferV1.model_validate_json(offer["offer_json"]))
            items.append(model_out_v1(row_to_model(row), offer_complete=complete))
    return {"items": items}


@v1_router.post("/models", status_code=201)
def create_directory_model(request: Request, payload: ModelCreateV1) -> ModelOutV1:
    try:
        return model_out_v1(create_model(request.app.state.settings.db_path, payload))
    except ValueError as exc:
        raise ApiError(409, "model_identity_conflict", str(exc)) from exc


@v1_router.patch("/models/{model_id}")
def patch_directory_model(request: Request, model_id: str, payload: ModelPatchV1) -> ModelOutV1:
    model_number = model_id_number(model_id)
    try:
        model = update_model(request.app.state.settings.db_path, model_number, payload)
    except ValueError as exc:
        raise ApiError(409, "model_identity_conflict", str(exc)) from exc
    if model is None:
        raise ApiError(404, "model_not_found", "模型不存在")
    complete = get_offer(request.app.state.settings.db_path, model_number)["offer_complete"]
    return model_out_v1(model, offer_complete=complete)


@v1_router.get("/models/{model_id}/offer")
def read_model_offer(request: Request, model_id: str) -> dict:
    return get_offer(request.app.state.settings.db_path, model_id_number(model_id))


@v1_router.put("/models/{model_id}/offer")
def write_model_offer(request: Request, model_id: str, payload: ModelOfferV1) -> dict:
    return save_offer(request.app.state.settings.db_path, model_id_number(model_id), payload)
