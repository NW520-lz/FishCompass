"""Daily collection schedule configuration, trigger execution, and demo fixture loader."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.adapters.offline_adapter import OfflineCollectorError, OfflineFixtureCollectorAdapter
from app.api_errors import ApiError
from app.config import Settings
from app.db import get_connection, utc_now_iso
from app.schemas import (
    CollectionRunOut,
    CollectionSettingsOut,
    CollectionSettingsUpdate,
    Dataset,
    ImportResultOut,
    ModelCreate,
)
from app.services.capture_service import SOURCES, available_capture_sources, enqueue_capture, get_capture_source
from app.services.ingestion_service import ingest_samples, record_failed_run
from app.services.matching_service import create_model, list_models


def _safe_zone(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"无效的时区名称: {tz_name}") from exc


def compute_next_run_at(
    *,
    enabled: bool,
    daily_time: str,
    tz_name: str,
    last_scheduled_date: str | None,
    now_utc: datetime | None = None,
) -> str | None:
    if not enabled:
        return None
    tz = _safe_zone(tz_name)
    now_local = (now_utc or datetime.now(timezone.utc)).astimezone(tz)
    hour, minute = (int(part) for part in daily_time.split(":"))
    candidate = now_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    today_str = now_local.strftime("%Y-%m-%d")
    if last_scheduled_date == today_str or now_local > candidate:
        candidate = candidate + timedelta(days=1)
    return candidate.isoformat()


def get_collection_settings(db_path: Path, *, now_utc: datetime | None = None) -> CollectionSettingsOut:
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM collection_settings WHERE id = 1").fetchone()
    next_at = compute_next_run_at(
        enabled=bool(row["enabled"]),
        daily_time=row["daily_time"],
        tz_name=row["timezone"],
        last_scheduled_date=row["last_scheduled_date"],
        now_utc=now_utc,
    )
    return CollectionSettingsOut(
        enabled=bool(row["enabled"]),
        daily_time=row["daily_time"],
        timezone=row["timezone"],
        adapter_type=row["adapter_type"],
        active_fixture=row["active_fixture"],
        stale_hours=row["stale_hours"],
        last_scheduled_date=row["last_scheduled_date"],
        updated_at=row["updated_at"],
        next_scheduled_at=next_at,
    )


def update_collection_settings(
    db_path: Path,
    payload: CollectionSettingsUpdate,
    *,
    now_utc: datetime | None = None,
) -> CollectionSettingsOut:
    _safe_zone(payload.timezone)
    hour, minute = (int(p) for p in payload.daily_time.split(":"))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("每日采集时间必须在 00:00 到 23:59 之间")

    now_iso = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE collection_settings
            SET enabled = ?,
                daily_time = ?,
                timezone = ?,
                adapter_type = ?,
                active_fixture = ?,
                stale_hours = ?,
                updated_at = ?
            WHERE id = 1
            """,
            (
                1 if payload.enabled else 0,
                payload.daily_time,
                payload.timezone,
                payload.adapter_type,
                payload.active_fixture,
                payload.stale_hours,
                now_iso,
            ),
        )
    return get_collection_settings(db_path, now_utc=now_utc)


def should_run_scheduled_now(settings: CollectionSettingsOut, now_utc: datetime | None = None) -> bool:
    """Return True if scheduled collection is enabled, past daily_time today, and not yet run today."""
    if not settings.enabled:
        return False
    tz = _safe_zone(settings.timezone)
    now_local = (now_utc or datetime.now(timezone.utc)).astimezone(tz)
    today_str = now_local.strftime("%Y-%m-%d")
    if settings.last_scheduled_date == today_str:
        return False
    hour, minute = (int(p) for p in settings.daily_time.split(":"))
    target_local = now_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return now_local >= target_local


def mark_scheduled_ran(db_path: Path, local_date_str: str) -> None:
    with get_connection(db_path) as conn:
        conn.execute(
            "UPDATE collection_settings SET last_scheduled_date = ?, updated_at = ? WHERE id = 1",
            (local_date_str, utc_now_iso()),
        )


def trigger_collection(
    db_path: Path,
    fixtures_dir: Path,
    *,
    trigger_type: str = "manual",
    fixture_name: str | None = None,
    simulate_failure: bool = False,
    run_at: str | None = None,
) -> tuple[ImportResultOut | None, CollectionRunOut | None]:
    """Execute one collection run using the configured adapter and persist success or failure."""
    settings = get_collection_settings(db_path)
    chosen_fixture = fixture_name or settings.active_fixture
    source_label = f"offline_fixture:{chosen_fixture}"

    adapter = OfflineFixtureCollectorAdapter(
        fixtures_dir,
        fixture_name=chosen_fixture,
        simulate_failure=simulate_failure,
    )
    try:
        samples = adapter.collect()
        result = ingest_samples(
            db_path,
            samples=samples,
            trigger_type=trigger_type,
            source=source_label,
            is_demo=True,
            run_at=run_at,
        )
        return result, None
    except OfflineCollectorError as exc:
        failed_run = record_failed_run(
            db_path,
            trigger_type=trigger_type,
            source=source_label,
            is_demo=True,
            error_message=str(exc),
            run_at=run_at,
        )
        return None, failed_run


def run_scheduler_tick(
    db_path: Path,
    fixtures_dir: Path,
    *,
    now_utc: datetime | None = None,
) -> tuple[bool, ImportResultOut | None, CollectionRunOut | None]:
    """Check schedule once and trigger collection if due."""
    now = now_utc or datetime.now(timezone.utc)
    settings = get_collection_settings(db_path, now_utc=now)
    if not should_run_scheduled_now(settings, now_utc=now):
        return False, None, None

    tz = _safe_zone(settings.timezone)
    today_str = now.astimezone(tz).strftime("%Y-%m-%d")
    result, failed = trigger_collection(
        db_path,
        fixtures_dir,
        trigger_type="scheduled",
        fixture_name=settings.active_fixture,
        run_at=now.isoformat(),
    )
    mark_scheduled_ran(db_path, today_str)
    return True, result, failed


DEMO_MODELS: list[ModelCreate] = [
    ModelCreate(
        name="Seedance 视频生成",
        category="video",
        aliases=["Seedance", "即梦 Seedance", "Seedance 2.0"],
        keywords=["Seedance", "Seedance API", "AI视频生成接口"],
        is_integrated=False,
        notes="未接入观察中：高需求低竞争参考案例",
    ),
    ModelCreate(
        name="Claude Code",
        category="llm",
        aliases=["Claude", "Claude API", "Anthropic Claude"],
        keywords=["Claude Code", "Claude中转", "Claude接口"],
        is_integrated=True,
        supported_features="支持 Claude Code / Cursor / Cline 编程工具接入，兼容 Anthropic 与 OpenAI 协议",
        billing_unit="按百万 Token 计费（1 美元额度档位可按需充值）",
        price_tiers="体验档 ¥9.9 / 20万Token；主力档 ¥39 / 100万Token；包月开发者档 ¥149",
        usage_limits="单 Key 默认并发 5 QPS，不支持恶意高频压测或违规内容生成",
        delivery_method="拍下后 10 分钟内自动/人工发专属 API Key + BaseURL + 接入文档",
        after_sales_policy="首日接入报错包调通，未消耗额度 7 天内可按比例退还",
        category_permission_confirmed=True,
        resale_eligibility_confirmed=True,
        notes="主力已接入可交付模型",
    ),
    ModelCreate(
        name="Gemini 2.5 Pro",
        category="llm",
        aliases=["Gemini", "Gemini Pro", "Google Gemini API"],
        keywords=["Gemini API", "Gemini 2.5", "Gemini中转"],
        is_integrated=True,
        supported_features="支持长上下文多模态理解与 Cherry Studio / NextChat 接入",
        billing_unit="按请求次数或百万 Token 混合计费",
        price_tiers="体验档 ¥12；标准档 ¥45",
        usage_limits="禁止高并发脚本刷量，单次请求上限 128K Token",
        delivery_method="发独立 API Key 与国内直连中转地址",
        after_sales_policy="提供客户端配置截图指导，7 天异常包换节点",
        category_permission_confirmed=True,
        resale_eligibility_confirmed=True,
        notes="多模态大模型补充线",
    ),
    ModelCreate(
        name="DeepSeek R1",
        category="llm",
        aliases=["DeepSeek", "满血R1", "DeepSeek API"],
        keywords=["DeepSeek R1", "满血R1", "DeepSeek接口"],
        is_integrated=True,
        supported_features="支持 R1 推理链与 V3 对话切换",
        billing_unit="按百万 Token 计费",
        price_tiers="",
        usage_limits="",
        delivery_method="",
        after_sales_policy="",
        category_permission_confirmed=False,
        resale_eligibility_confirmed=False,
        notes="已接入但报价与交付信息尚待补全（用于演示草稿待补项检查）",
    ),
    ModelCreate(
        name="Codex 编程额度",
        category="llm",
        aliases=["Codex", "OpenAI Codex"],
        keywords=["Codex", "Codex CLI", "Codex额度"],
        is_integrated=False,
        notes="样本较少观察中",
    ),
]


def load_demo_workspace(db_path: Path, fixtures_dir: Path) -> dict:
    """Idempotently seed demo models and run offline Day 1 collection."""
    existing_names = {m.name.lower() for m in list_models(db_path)}
    created_count = 0
    for model_payload in DEMO_MODELS:
        if model_payload.name.lower() not in existing_names:
            create_model(db_path, model_payload)
            created_count += 1

    result, failed = trigger_collection(
        db_path,
        fixtures_dir,
        trigger_type="demo_seed",
        fixture_name="offline_day1.json",
    )
    return {
        "models_created": created_count,
        "import_result": result,
        "failed_run": failed,
    }

def _capture_target(schedule: sqlite3.Row, now: datetime) -> tuple[datetime, str]:
    local_now = now.astimezone(_safe_zone(schedule["timezone"]))
    hour, minute = (int(part) for part in schedule["local_time"].split(":"))
    target = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0, fold=0)
    return target, local_now.date().isoformat()


def get_capture_schedule(
    db_path: Path, *, now_utc: datetime | None = None, settings: Settings | None = None,
) -> dict:
    now = now_utc or datetime.now(timezone.utc)
    with get_connection(db_path) as conn:
        conn.execute("BEGIN")
        row = conn.execute("SELECT * FROM capture_schedule WHERE id = 1").fetchone()
        next_run_at = None
        if row["enabled"] and row["source_id"] in available_capture_sources(settings):
            target, day = _capture_target(row, now)
            scheduled = conn.execute(
                "SELECT 1 FROM scheduled_capture_days WHERE local_day = ?", (day,),
            ).fetchone()
            if scheduled is not None:
                target += timedelta(days=1)
            next_run_at = target.astimezone(timezone.utc).isoformat()
        source = SOURCES.get(row["source_id"])
        results = conn.execute(
            """
            SELECT
                MAX(CASE WHEN status = 'success' AND coverage_complete = 1 THEN finished_at END) AS latest_success_at,
                MAX(CASE WHEN status IN ('failed', 'interrupted') OR
                    (status = 'success' AND coverage_complete = 0) THEN finished_at END) AS latest_failure_at
            FROM collection_runs
            WHERE source = ? AND is_demo = ? AND trigger_type IN ('capture_manual', 'capture_scheduled')
            """,
            (row["source_id"], int(source is not None and source.dataset == "demo")),
        ).fetchone()
    return {
        "enabled": bool(row["enabled"]), "source_id": row["source_id"],
        "timezone": row["timezone"], "local_time": row["local_time"], "next_run_at": next_run_at,
        "latest_success_at": results["latest_success_at"], "latest_failure_at": results["latest_failure_at"],
    }


def update_capture_schedule(
    db_path: Path, *, enabled: bool, source_id: str, timezone_name: str, local_time: str,
    settings: Settings | None = None,
) -> dict:
    get_capture_source(source_id, settings)
    try:
        _safe_zone(timezone_name)
    except ValueError as exc:
        raise ApiError(422, "validation_error", "请检查请求字段", {"timezone": "请填写有效的 IANA 时区"}) from exc
    with get_connection(db_path) as conn:
        conn.execute(
            "UPDATE capture_schedule SET enabled = ?, source_id = ?, timezone = ?, local_time = ? WHERE id = 1",
            (int(enabled), source_id, timezone_name, local_time),
        )
    return get_capture_schedule(db_path, settings=settings)


def run_capture_scheduler_tick(
    db_path: Path, *, now_utc: datetime | None = None, settings: Settings | None = None,
) -> str | None:
    now = now_utc or datetime.now(timezone.utc)
    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM capture_schedule WHERE id = 1").fetchone()
        if not row["enabled"] or row["source_id"] not in available_capture_sources(settings):
            return None
        target, day = _capture_target(row, now)
        if now < target.astimezone(timezone.utc):
            return None
        return enqueue_capture(
            db_path, source_id=row["source_id"], trigger="capture_scheduled", scheduled_day=day, connection=conn,
            settings=settings,
        )


def latest_capture_due_at(
    conn: sqlite3.Connection, dataset: Dataset, *, now_utc: datetime | None = None,
) -> datetime | None:
    row = conn.execute("SELECT * FROM capture_schedule WHERE id = 1").fetchone()
    source = SOURCES.get(row["source_id"])
    if not row["enabled"] or source is None or source.dataset != dataset:
        return None
    now = now_utc or datetime.now(timezone.utc)
    target, _ = _capture_target(row, now)
    if now < target.astimezone(timezone.utc):
        target -= timedelta(days=1)
    return target.astimezone(timezone.utc)
