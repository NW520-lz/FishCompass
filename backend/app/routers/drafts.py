"""Listing drafts and OpenAI-compatible AI settings endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from app.schemas import (
    AiSettingsOut,
    AiSettingsUpdate,
    DraftCreateRequest,
    DraftGenerateRequest,
    DraftOut,
    DraftUpdateRequest,
)
from app.services.draft_service import (
    ModelNotReadyError,
    create_manual_draft,
    delete_draft,
    generate_listing_draft,
    get_ai_settings,
    list_drafts,
    update_ai_settings,
    update_draft,
)

router = APIRouter(tags=["drafts"])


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
