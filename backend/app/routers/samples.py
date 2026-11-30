"""Sample import and deduplicated product explorer endpoints."""

from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile

from app.adapters.file_import_adapter import parse_csv_bytes, parse_json_bytes, parse_json_records
from app.schemas import ImportResultOut, JsonImportRequest, ProductObservationOut, ProductSummaryOut
from app.services.ingestion_service import get_product_history, ingest_samples, list_products

router = APIRouter(tags=["samples"])


@router.post("/api/samples/import-csv", response_model=ImportResultOut)
async def import_csv_samples(
    request: Request,
    file: UploadFile = File(...),
    source: str = Form("csv_import"),
    is_demo: bool = Form(False),
) -> ImportResultOut:
    content = await file.read()
    try:
        samples = parse_csv_bytes(content, default_source=source, default_is_demo=is_demo)
        return ingest_samples(
            request.app.state.settings.db_path,
            samples=samples,
            trigger_type="csv_import",
            source=source,
            is_demo=is_demo,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/api/samples/import-json", response_model=ImportResultOut)
async def import_json_file(
    request: Request,
    file: UploadFile = File(...),
    source: str = Form("json_import"),
    is_demo: bool = Form(False),
) -> ImportResultOut:
    content = await file.read()
    try:
        samples = parse_json_bytes(content, default_source=source, default_is_demo=is_demo)
        actual_source = samples[0].source if samples else source
        actual_demo = any(s.is_demo for s in samples) or is_demo
        return ingest_samples(
            request.app.state.settings.db_path,
            samples=samples,
            trigger_type="json_import",
            source=actual_source,
            is_demo=actual_demo,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/api/samples/import-json-body", response_model=ImportResultOut)
def import_json_body(request: Request, payload: JsonImportRequest) -> ImportResultOut:
    try:
        samples = parse_json_records(
            payload.items,
            default_source=payload.source,
            default_is_demo=payload.is_demo,
        )
        return ingest_samples(
            request.app.state.settings.db_path,
            samples=samples,
            trigger_type="json_import",
            source=payload.source,
            is_demo=payload.is_demo,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/api/products", response_model=list[ProductSummaryOut])
def get_products(
    request: Request,
    q: str = Query(""),
    source: str = Query(""),
    is_demo: bool | None = Query(None),
    missing_only: bool = Query(False),
    run_id: int | None = Query(None),
) -> list[ProductSummaryOut]:
    return list_products(
        request.app.state.settings.db_path,
        q=q,
        source=source,
        is_demo=is_demo,
        missing_only=missing_only,
        run_id=run_id,
    )


@router.get("/api/products/{item_id}/history", response_model=list[ProductObservationOut])
def get_item_history(
    request: Request, item_id: str, is_demo: bool | None = Query(None),
) -> list[ProductObservationOut]:
    return get_product_history(request.app.state.settings.db_path, item_id, is_demo=is_demo)
