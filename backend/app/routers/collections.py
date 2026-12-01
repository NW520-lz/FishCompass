"""Collection runs, schedule settings, manual triggers, and demo seed endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.schemas import (
    CollectionRunOut,
    CollectionSettingsOut,
    CollectionSettingsUpdate,
    CollectionStatusOut,
    TriggerCollectionRequest,
)
from app.services.capture_service import available_capture_sources, enqueue_capture
from app.services.ingestion_service import list_runs
from app.services.ranking_service import build_collection_status
from app.services.scheduler_service import (
    get_capture_schedule,
    get_collection_settings,
    load_demo_workspace,
    trigger_collection,
    update_capture_schedule,
    update_collection_settings,
)

router = APIRouter(tags=["collections"])


@router.get("/api/collections/status", response_model=CollectionStatusOut)
def get_status(request: Request) -> CollectionStatusOut:
    db_path = request.app.state.settings.db_path
    settings = get_collection_settings(db_path)
    return build_collection_status(
        db_path,
        stale_hours=settings.stale_hours,
        next_scheduled_at=settings.next_scheduled_at,
    )


@router.get("/api/collections/runs", response_model=list[CollectionRunOut])
def get_runs(request: Request, limit: int = Query(30, ge=1, le=200)) -> list[CollectionRunOut]:
    return list_runs(request.app.state.settings.db_path, limit=limit)


@router.get("/api/collections/settings", response_model=CollectionSettingsOut)
def get_settings_route(request: Request) -> CollectionSettingsOut:
    return get_collection_settings(request.app.state.settings.db_path)


@router.put("/api/collections/settings", response_model=CollectionSettingsOut)
def put_settings_route(
    request: Request, payload: CollectionSettingsUpdate
) -> CollectionSettingsOut:
    try:
        return update_collection_settings(request.app.state.settings.db_path, payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/api/collections/trigger")
def post_trigger(request: Request, payload: TriggerCollectionRequest) -> dict:
    app_settings = request.app.state.settings
    result, failed = trigger_collection(
        app_settings.db_path,
        app_settings.fixtures_dir,
        trigger_type="manual",
        fixture_name=payload.fixture_name,
        simulate_failure=payload.simulate_failure,
    )
    if failed is not None:
        return {
            "ok": False,
            "run": failed,
            "duplicate_skipped": False,
            "message": failed.error_message or "采集失败，已保留最近一次成功样本。",
        }
    assert result is not None
    return {
        "ok": True,
        "run": result.run,
        "duplicate_skipped": result.duplicate_skipped,
        "message": result.message,
    }


@router.post("/api/collections/load-demo")
def post_load_demo(request: Request) -> dict:
    app_settings = request.app.state.settings
    res = load_demo_workspace(app_settings.db_path, app_settings.fixtures_dir)
    import_res = res["import_result"]
    return {
        "ok": True,
        "models_created": res["models_created"],
        "run": import_res.run if import_res else None,
        "duplicate_skipped": import_res.duplicate_skipped if import_res else False,
        "message": (
            f"演示环境就绪：新增 {res['models_created']} 个示例模型，"
            + (import_res.message if import_res else "")
        ),
    }

v1_router = APIRouter(prefix="/api/v1", tags=["collections"])


class CaptureRequest(BaseModel):
    source_id: Annotated[str, Field(min_length=1, max_length=128)]


class CaptureScheduleRequest(CaptureRequest):
    enabled: bool
    timezone: Annotated[str, Field(min_length=1, max_length=128)]
    local_time: Annotated[str, Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")]


@v1_router.get("/capture-sources")
def get_capture_sources(request: Request) -> dict:
    settings = request.app.state.settings
    fixtures = settings.fixtures_dir
    items = []
    for source_id, source in available_capture_sources(settings).items():
        available = True
        if source.fixture is not None:
            path = (fixtures / source.fixture).resolve()
            available = path.parent == fixtures.resolve() and path.is_file()
        items.append({
            "id": source_id, "name": source.name, "dataset": source.dataset,
            "available": available, "unavailable_reason": None if available else "找不到离线样本文件",
        })
    return {"items": items}


@v1_router.get("/capture-schedule")
def get_capture_schedule_route(request: Request) -> dict:
    settings = request.app.state.settings
    return get_capture_schedule(settings.db_path, settings=settings)


@v1_router.put("/capture-schedule")
def put_capture_schedule_route(request: Request, payload: CaptureScheduleRequest) -> dict:
    return update_capture_schedule(
        request.app.state.settings.db_path, enabled=payload.enabled, source_id=payload.source_id,
        timezone_name=payload.timezone, local_time=payload.local_time, settings=request.app.state.settings,
    )


@v1_router.post("/capture-runs", status_code=202)
def post_capture_run(
    request: Request, payload: CaptureRequest,
    idempotency_key: Annotated[str | None, Header(min_length=1, max_length=200)] = None,
) -> dict:
    return {"job_id": enqueue_capture(
        request.app.state.settings.db_path, source_id=payload.source_id,
        trigger="capture_manual", idempotency_key=idempotency_key, settings=request.app.state.settings,
    )}
