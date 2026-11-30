"""Listing drafts and OpenAI-compatible AI settings endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Path, Query, Request

from app.api_errors import ApiError
from app.schemas import (
    AiSettingsOut,
    AiSettingsUpdate,
    DraftCreateRequest,
    DraftGenerateRequest,
    DraftGenerateV1,
    DraftOut,
    DraftRevisionCreateV1,
    DraftUpdateRequest,
)
from app.services.draft_service import (
    ModelNotReadyError,
    create_manual_draft,
    delete_draft,
    generate_listing_draft,
    get_ai_settings,
    list_drafts,
    model_drafts,
    read_draft,
    request_draft,
    save_draft_revision,
    update_ai_settings,
    update_draft,
)
from app.services.matching_service import model_id_number

router = APIRouter(tags=["drafts"])
v1_router = APIRouter(tags=["drafts"])


@v1_router.get("/models/{model_id}/drafts")
def list_model_drafts(request: Request, model_id: str) -> dict:
    return {"items": model_drafts(request.app.state.settings.db_path, model_id_number(model_id))}


@v1_router.post("/models/{model_id}/drafts", status_code=202)
def queue_draft(
    request: Request, model_id: str, payload: DraftGenerateV1,
    idempotency_key: Annotated[str | None, Header(max_length=255)] = None,
) -> dict:
    job_id = request_draft(request.app.state.jobs, model_id_number(model_id), payload, idempotency_key)
    return {"job_id": job_id}


DraftId = Annotated[str, Path(max_length=64)]


def draft_number(draft_id: str) -> int:
    if not draft_id.isascii() or not draft_id.isdecimal() or not 0 < int(draft_id) < 2**63:
        raise ApiError(404, "draft_not_found", "草稿不存在")
    return int(draft_id)


@v1_router.get("/drafts/{draft_id}")
def read_draft_route(
    request: Request, draft_id: DraftId,
    revision_id: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
) -> dict:
    return read_draft(request.app.state.settings.db_path, draft_number(draft_id), revision_id)


@v1_router.post("/drafts/{draft_id}/revisions", status_code=201)
def save_draft_route(
    request: Request, draft_id: DraftId, payload: DraftRevisionCreateV1,
    idempotency_key: Annotated[str | None, Header(max_length=255)] = None,
) -> dict:
    return save_draft_revision(request.app.state.settings.db_path, draft_number(draft_id), payload, idempotency_key)


@router.get("/api/settings/ai", response_model=AiSettingsOut)
def get_ai_settings_route(request: Request) -> AiSettingsOut:
    return get_ai_settings(request.app.state.settings.db_path)


@router.put("/api/settings/ai", response_model=AiSettingsOut)
def put_ai_settings_route(request: Request, payload: AiSettingsUpdate) -> AiSettingsOut:
    return update_ai_settings(request.app.state.settings.db_path, payload)


@router.get("/api/drafts", response_model=list[DraftOut])
def get_drafts_route(request: Request, model_id: int | None = Query(None)) -> list[DraftOut]:
    return list_drafts(request.app.state.settings.db_path, model_id=model_id)


@router.post("/api/models/{model_id}/drafts/generate", response_model=DraftOut, status_code=201)
def post_generate_draft(
    request: Request, model_id: int, payload: DraftGenerateRequest
) -> DraftOut:
    try:
        return generate_listing_draft(
            request.app.state.settings.db_path,
            model_id,
            angle_hint=payload.angle_hint,
            version_label=payload.version_label,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ModelNotReadyError as exc:
        raise HTTPException(
            status_code=422,
            detail={"message": str(exc), "missing_items": exc.missing_items},
        ) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"AI 生成草稿失败: {exc}") from exc


@router.post("/api/models/{model_id}/drafts", response_model=DraftOut, status_code=201)
def post_manual_draft(
    request: Request, model_id: int, payload: DraftCreateRequest
) -> DraftOut:
    try:
        return create_manual_draft(request.app.state.settings.db_path, model_id, payload)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ModelNotReadyError as exc:
        raise HTTPException(
            status_code=422,
            detail={"message": str(exc), "missing_items": exc.missing_items},
        ) from exc


@router.put("/api/drafts/{draft_id}", response_model=DraftOut)
def put_draft(request: Request, draft_id: int, payload: DraftUpdateRequest) -> DraftOut:
    updated = update_draft(request.app.state.settings.db_path, draft_id, payload)
    if updated is None:
        raise HTTPException(status_code=404, detail="草稿不存在")
    return updated


@router.delete("/api/drafts/{draft_id}")
def remove_draft(request: Request, draft_id: int) -> dict[str, bool]:
    try:
        deleted = delete_draft(request.app.state.settings.db_path, draft_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="草稿不存在")
    return {"deleted": True}
