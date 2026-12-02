"""Shared v1 HTTP router for the local workbench."""

from __future__ import annotations

import base64
import json
from dataclasses import asdict, replace
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, Header, Query, Request, UploadFile

from app.api_errors import ApiError, utc_timestamp
from app.db import get_connection
from app.routers.discovery import v1_router as discovery_router
from app.routers.drafts import v1_router as draft_router
from app.routers.models import v1_router as model_router
from app.routers.opportunities import v1_router as evidence_router
from app.schemas import CaptureRunV1, Dataset, ObservationV1
from app.services.browser_market_service import (
    BrowserSample,
    browser_market_board,
    save_browser_sample,
)
from app.services.ingestion_service import (
    BatchMetadata,
    list_capture_runs_v1,
    list_observations_v1,
)
from app.services.jobs_service import request_fingerprint
from app.services.keyword_service import KeywordRequest, recommend_keywords
from app.services.matching_service import enabled_search_terms, snapshot_model_directory
from app.services.normalization import normalize_term

router = APIRouter(prefix="/api/v1")
router.include_router(model_router)
router.include_router(evidence_router)
router.include_router(draft_router)
router.include_router(discovery_router)
MAX_IMPORT_BYTES = 16 * 1024 * 1024


@router.post("/browser-market/samples")
def submit_browser_sample(request: Request, payload: BrowserSample) -> dict:
    return save_browser_sample(request.app.state.settings.db_path, payload)


@router.get("/browser-market/opportunities")
def read_browser_market(
    request: Request,
    source: Annotated[str | None, Query(max_length=160)] = None,
    sort: Literal["trending", "popular", "new"] = "trending",
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    return browser_market_board(request.app.state.settings.db_path, source=source, sort=sort, limit=limit, offset=offset)


@router.post("/browser-market/keyword-suggestions")
def browser_keyword_suggestions(request: Request, payload: KeywordRequest) -> dict:
    return recommend_keywords(request.app.state.settings.db_path, payload)


def _coverage_keywords(values: list[str] | None) -> list[str]:
    terms: dict[str, str] = {}
    for raw in values or []:
        raw = raw.strip()
        if raw.startswith("["):
            try:
                items = json.loads(raw)
            except ValueError as exc:
                raise ApiError(422, "validation_error", "覆盖词列表格式错误", {"covered_keywords": "invalid JSON array"}) from exc
            if any(not isinstance(item, str) for item in items):
                raise ApiError(422, "validation_error", "覆盖词必须为字符串", {"covered_keywords": "expected strings"})
        else:
            items = raw.split(",")
        for item in items:
            if key := normalize_term(item):
                terms.setdefault(key, item.strip())
    return [terms[key] for key in sorted(terms)]


@router.post("/imports", status_code=202)
def submit_import(
    request: Request,
    file: Annotated[UploadFile, File()],
    dataset: Annotated[Dataset, Form()],
    source_name: Annotated[str, Form(min_length=1, max_length=200)],
    observed_at: Annotated[str, Form()],
    covered_keywords: Annotated[list[str] | None, Form()] = None,
    coverage_complete: Annotated[bool, Form()] = False,
    idempotency_key: Annotated[str | None, Header(max_length=255)] = None,
) -> dict[str, str]:
    source_name = source_name.strip()
    if not source_name:
        raise ApiError(422, "validation_error", "请填写来源名称", {"source_name": "required"})
    try:
        stamp = utc_timestamp(observed_at)
    except ValueError as exc:
        raise ApiError(422, "validation_error", str(exc), {"observed_at": str(exc)}) from exc
    file_format = Path(file.filename or "").suffix.lower().removeprefix(".")
    if file_format not in {"csv", "json"}:
        raise ApiError(422, "validation_error", "请上传 CSV 或 JSON 文件", {"file": "unsupported format"})
    content = file.file.read(MAX_IMPORT_BYTES + 1)
    if not content or len(content) > MAX_IMPORT_BYTES:
        raise ApiError(422, "validation_error", "文件大小必须在 1 字节至 16 MiB 之间", {"file": "invalid size"})

    batch = BatchMetadata(
        observed_at=stamp,
        covered_keywords=_coverage_keywords(covered_keywords),
        coverage_complete=coverage_complete,
    )
    payload = {
        "file_format": file_format,
        "dataset": dataset,
        "source_name": source_name,
        "batch": batch.fingerprint_metadata(),
        "content": base64.b64encode(content).decode("ascii"),
    }
    fingerprint = request_fingerprint(payload) if idempotency_key is not None else None
    with get_connection(request.app.state.settings.db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        snapshot = snapshot_model_directory(conn)
        submitted_terms = {normalize_term(term) for term in batch.covered_keywords}
        complete = coverage_complete and enabled_search_terms(snapshot).keys() <= submitted_terms
        payload["batch"] = asdict(replace(
            batch, model_snapshot=snapshot, coverage_complete=complete,
            declared_coverage_complete=coverage_complete,
        ))
        job_id = request.app.state.jobs.enqueue_in_transaction(
            conn, "import", payload, route="/api/v1/imports", key=idempotency_key, fingerprint=fingerprint,
        )
    return {"job_id": job_id}


@router.get("/jobs/{job_id}")
def get_job(request: Request, job_id: str) -> dict:
    return request.app.state.jobs.get(job_id)


@router.get("/capture-runs")
def get_capture_runs(request: Request, dataset: Dataset = "market") -> dict[str, list[CaptureRunV1]]:
    return {"items": list_capture_runs_v1(request.app.state.settings.db_path, dataset)}


@router.get("/observations")
def get_observations(
    request: Request,
    run_id: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
    item_id: Annotated[str | None, Query(min_length=1)] = None,
    dataset: Dataset | None = None,
) -> dict[str, list[ObservationV1]]:
    if run_id is None and item_id is None:
        raise ApiError(422, "validation_error", "请提供批次或商品标识", {"run_id": "required with no item_id"})
    run_number = None
    if run_id is not None:
        if not run_id.isascii() or not run_id.isdecimal() or not 0 < int(run_id) < 2**63:
            raise ApiError(404, "capture_run_not_found", "批次不存在")
        run_number = int(run_id)
    return {
        "items": list_observations_v1(
            request.app.state.settings.db_path, run_id=run_number, item_id=item_id, dataset=dataset,
        )
    }
