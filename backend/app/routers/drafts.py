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
    PlaybookEvolveOutV1,
    PlaybookEvolveRequestV1,
    PlaybookRuleCreateV1,
    PlaybookRuleOutV1,
    StrategyRecommendRequestV1,
    StrategyRecommendationOutV1,
)
from app.services.draft_agent_service import (
    add_playbook_rule,
    delete_playbook_rule,
    evolve_playbook,
    list_playbook_rules,
    recommend_draft_strategy,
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


@v1_router.post("/models/{model_id}/strategy-recommendations", response_model=StrategyRecommendationOutV1)
def post_strategy_recommendations(
    request: Request,
    model_id: str,
    payload: StrategyRecommendRequestV1 | None = None,
) -> StrategyRecommendationOutV1:
    body = payload or StrategyRecommendRequestV1()
    return recommend_draft_strategy(
        request.app.state.settings.db_path,
        model_id_number(model_id),
        evidence_run_id=body.evidence_run_id,
        use_ai=body.use_ai,
    )


@v1_router.get("/models/{model_id}/playbook")
def get_model_playbook(request: Request, model_id: str) -> dict[str, list[PlaybookRuleOutV1]]:
    return {"items": list_playbook_rules(request.app.state.settings.db_path, model_id_number(model_id))}


@v1_router.post("/models/{model_id}/playbook", response_model=PlaybookRuleOutV1, status_code=201)
def post_model_playbook_rule(
    request: Request, model_id: str, payload: PlaybookRuleCreateV1,
) -> PlaybookRuleOutV1:
    return add_playbook_rule(request.app.state.settings.db_path, model_id_number(model_id), payload)


@v1_router.delete("/models/{model_id}/playbook/{rule_id}")
def delete_model_playbook_rule(request: Request, model_id: str, rule_id: str) -> dict[str, bool]:
    if not rule_id.isascii() or not rule_id.isdecimal() or not 0 < int(rule_id) < 2**63:
        raise ApiError(404, "playbook_rule_not_found", "进化规则不存在")
    deleted = delete_playbook_rule(request.app.state.settings.db_path, model_id_number(model_id), int(rule_id))
    if not deleted:
        raise ApiError(404, "playbook_rule_not_found", "进化规则不存在")
    return {"deleted": True}


@v1_router.post("/models/{model_id}/playbook/evolve", response_model=PlaybookEvolveOutV1)
def post_evolve_model_playbook(
    request: Request,
    model_id: str,
    payload: PlaybookEvolveRequestV1 | None = None,
) -> PlaybookEvolveOutV1:
    body = payload or PlaybookEvolveRequestV1()
    return evolve_playbook(
        request.app.state.settings.db_path,
        model_id_number(model_id),
        evidence_run_id=body.evidence_run_id,
        use_ai=body.use_ai,
    )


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
