"""Structured errors and UTC timestamps for the v1 HTTP contract."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:[0-5]\d)")


class ApiError(Exception):
    def __init__(
        self, status_code: int, code: str, message: str, fields: dict | None = None
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error = {"code": code, "message": message, "fields": fields or {}}


def utc_timestamp(value: str) -> str:
    if not TIMESTAMP.fullmatch(value):
        raise ValueError("请填写含时区的 RFC 3339 时间")
    try:
        return datetime.fromisoformat(value).astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError) as exc:
        raise ValueError("请填写有效的 RFC 3339 时间") from exc


def response_timestamp(value: str, *, fallback: str | None = None) -> str:
    """Read old date/time encodings using UTC when the prototype omitted a zone."""
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        if fallback is None:
            raise
        stamp = datetime.fromisoformat(fallback)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc).isoformat()


def _v1_request(request: Request) -> bool:
    return request.url.path == "/api/v1" or request.url.path.startswith("/api/v1/")


def _error_response(exc: ApiError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"error": exc.error})


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
        return _error_response(exc)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        if not _v1_request(request):
            return await request_validation_exception_handler(request, exc)
        fields = {
            ".".join(str(part) for part in error["loc"][1:]) or "request": error["msg"]
            for error in exc.errors()
        }
        return _error_response(ApiError(422, "validation_error", "请检查请求字段", fields))

    @app.exception_handler(HTTPException)
    async def mapped_http_error(request: Request, exc: HTTPException):
        if not _v1_request(request):
            return await http_exception_handler(request, exc)
        codes = {404: "not_found", 405: "method_not_allowed", 422: "validation_error"}
        response = _error_response(
            ApiError(exc.status_code, codes.get(exc.status_code, "http_error"), str(exc.detail))
        )
        response.headers.update(exc.headers or {})
        return response
