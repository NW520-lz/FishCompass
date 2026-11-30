"""AI settings, readiness validation, and listing draft generation & CRUD."""

from __future__ import annotations

import json
from pathlib import Path

from app.adapters.copywriter_base import (
    CopywriterAdapter,
    DraftGenerationInput,
    scan_and_sanitize_sensitive_words,
)
from app.adapters.openai_copywriter import LocalTemplateCopywriter, OpenAICompatibleCopywriter
from app.db import get_connection, json_loads_list, utc_now_iso
from app.schemas import (
    AiSettingsOut,
    AiSettingsUpdate,
    DraftCreateRequest,
    DraftOut,
    DraftUpdateRequest,
)
from app.services.ingestion_service import get_latest_success_run
from app.services.matching_service import get_model_by_id, get_run_observations, match_observations_to_model
from app.services.ranking_service import extract_competitor_insights


class ModelNotReadyError(ValueError):
    """Raised when a model lacks confirmed readiness fields required for draft generation."""

    def __init__(self, missing_items: list[str]) -> None:
        self.missing_items = missing_items
        super().__init__("模型暂不满足草稿生成条件：" + "、".join(missing_items))


def _mask_secret(secret: str) -> str:
    cleaned = secret.strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 8:
        return "****"
    return f"{cleaned[:4]}****{cleaned[-4:]}"


def get_ai_settings(db_path: Path) -> AiSettingsOut:
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM ai_settings WHERE id = 1").fetchone()
    return AiSettingsOut(
        base_url=row["base_url"],
        api_key_configured=bool(row["api_key"].strip()),
        api_key_masked=_mask_secret(row["api_key"]),
        model_name=row["model_name"],
        temperature=row["temperature"],
        updated_at=row["updated_at"],
    )


def update_ai_settings(db_path: Path, payload: AiSettingsUpdate) -> AiSettingsOut:
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        current = conn.execute("SELECT api_key FROM ai_settings WHERE id = 1").fetchone()
        next_key = current["api_key"] if payload.api_key is None else payload.api_key.strip()
        conn.execute(
            """
            UPDATE ai_settings
            SET base_url = ?, api_key = ?, model_name = ?, temperature = ?, updated_at = ?
            WHERE id = 1
            """,
            (
                payload.base_url.strip(),
                next_key,
                payload.model_name.strip() or "deepseek-chat",
                payload.temperature,
                now,
            ),
        )
    return get_ai_settings(db_path)


def _get_raw_ai_config(db_path: Path) -> tuple[str, str, str, float]:
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM ai_settings WHERE id = 1").fetchone()
    return row["base_url"], row["api_key"], row["model_name"], float(row["temperature"])


def _row_to_draft(row) -> DraftOut:
    return DraftOut(
        id=row["id"],
        model_id=row["model_id"],
        model_name=row["model_name"],
        version_label=row["version_label"],
        title=row["title"],
        price_display=row["price_display"],
        body=row["body"],
        selling_points=json_loads_list(row["selling_points_json"]),
        cover_layout_notes=row["cover_layout_notes"],
        generator_source=row["generator_source"],
        compliance_warnings=json_loads_list(row["compliance_warnings_json"]),
        status=row["status"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def list_drafts(db_path: Path, *, model_id: int | None = None) -> list[DraftOut]:
    with get_connection(db_path) as conn:
        if model_id is not None:
            rows = conn.execute(
                """
                SELECT d.*, m.name AS model_name
                FROM listing_drafts d
                JOIN monitored_models m ON m.id = d.model_id
                WHERE d.model_id = ?
                ORDER BY d.updated_at DESC, d.id DESC
                """,
                (model_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT d.*, m.name AS model_name
                FROM listing_drafts d
                JOIN monitored_models m ON m.id = d.model_id
                ORDER BY d.updated_at DESC, d.id DESC
                """
            ).fetchall()
    return [_row_to_draft(r) for r in rows]


def get_draft_by_id(db_path: Path, draft_id: int) -> DraftOut | None:
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT d.*, m.name AS model_name
            FROM listing_drafts d
            JOIN monitored_models m ON m.id = d.model_id
            WHERE d.id = ?
            """,
            (draft_id,),
        ).fetchone()
    return _row_to_draft(row) if row is not None else None


def _next_version_label(db_path: Path, model_id: int) -> str:
    with get_connection(db_path) as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM listing_drafts WHERE model_id = ?",
            (model_id,),
        ).fetchone()[0]
    return f"v{int(count) + 1}"


def generate_listing_draft(
    db_path: Path,
    model_id: int,
    *,
    angle_hint: str = "",
    version_label: str = "",
    copywriter: CopywriterAdapter | None = None,
) -> DraftOut:
    model = get_model_by_id(db_path, model_id)
    if model is None:
        raise LookupError(f"模型 #{model_id} 不存在")
    if not model.readiness.ready:
        raise ModelNotReadyError(model.readiness.missing_items)

    latest_run = get_latest_success_run(db_path)
    matched_samples = (
        match_observations_to_model(get_run_observations(db_path, latest_run.id), model)
        if latest_run is not None
        else []
    )
    insights = extract_competitor_insights(matched_samples)
    prices = [s.price for s in matched_samples if s.price is not None]
    price_band_summary = (
        f"样本标价区间 ¥{min(prices):.2f} - ¥{max(prices):.2f}" if prices else "暂无同行价格样本"
    )

    payload = DraftGenerationInput(
        model_name=model.name,
        category=model.category,
        supported_features=model.supported_features,
        billing_unit=model.billing_unit,
        price_tiers=model.price_tiers,
        usage_limits=model.usage_limits,
        delivery_method=model.delivery_method,
        after_sales_policy=model.after_sales_policy,
        top_keywords=insights.top_keywords,
        selling_points=insights.selling_points,
        price_band_summary=price_band_summary,
        cover_suggestions=insights.cover_suggestions,
        angle_hint=angle_hint,
    )

    if copywriter is None:
        base_url, api_key, model_name, temperature = _get_raw_ai_config(db_path)
        if api_key.strip():
            copywriter = OpenAICompatibleCopywriter(
                base_url=base_url,
                api_key=api_key,
                model_name=model_name,
                temperature=temperature,
            )
        else:
            copywriter = LocalTemplateCopywriter()

    generated = copywriter.generate(payload)
    chosen_version = version_label.strip() or _next_version_label(db_path, model_id)
    now = utc_now_iso()

    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO listing_drafts (
                model_id, version_label, title, price_display, body,
                selling_points_json, cover_layout_notes, generator_source,
                compliance_warnings_json, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?)
            """,
            (
                model_id,
                chosen_version,
                generated.title,
                generated.price_display,
                generated.body,
                json.dumps(generated.selling_points, ensure_ascii=False),
                generated.cover_layout_notes,
                generated.generator_source,
                json.dumps(generated.compliance_warnings, ensure_ascii=False),
                now,
                now,
            ),
        )
        draft_id = int(cursor.lastrowid)

    created = get_draft_by_id(db_path, draft_id)
    assert created is not None
    return created


def create_manual_draft(db_path: Path, model_id: int, payload: DraftCreateRequest) -> DraftOut:
    model = get_model_by_id(db_path, model_id)
    if model is None:
        raise LookupError(f"模型 #{model_id} 不存在")
    if not model.readiness.ready:
        raise ModelNotReadyError(model.readiness.missing_items)

    title, w1 = scan_and_sanitize_sensitive_words(payload.title.strip())
    body, w2 = scan_and_sanitize_sensitive_words(payload.body.strip())
    cover, w3 = scan_and_sanitize_sensitive_words(payload.cover_layout_notes.strip())
    now = utc_now_iso()

    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO listing_drafts (
                model_id, version_label, title, price_display, body,
                selling_points_json, cover_layout_notes, generator_source,
                compliance_warnings_json, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'manual', ?, ?, ?, ?)
            """,
            (
                model_id,
                payload.version_label.strip(),
                title,
                payload.price_display.strip(),
                body,
                json.dumps(payload.selling_points, ensure_ascii=False),
                cover,
                json.dumps(w1 + w2 + w3, ensure_ascii=False),
                payload.status,
                now,
                now,
            ),
        )
        draft_id = int(cursor.lastrowid)

    created = get_draft_by_id(db_path, draft_id)
    assert created is not None
    return created


def update_draft(db_path: Path, draft_id: int, payload: DraftUpdateRequest) -> DraftOut | None:
    existing = get_draft_by_id(db_path, draft_id)
    if existing is None:
        return None

    title, w1 = scan_and_sanitize_sensitive_words(payload.title.strip())
    body, w2 = scan_and_sanitize_sensitive_words(payload.body.strip())
    cover, w3 = scan_and_sanitize_sensitive_words(payload.cover_layout_notes.strip())
    now = utc_now_iso()

    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE listing_drafts
            SET version_label = ?,
                title = ?,
                price_display = ?,
                body = ?,
                selling_points_json = ?,
                cover_layout_notes = ?,
                compliance_warnings_json = ?,
                status = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                payload.version_label.strip(),
                title,
                payload.price_display.strip(),
                body,
                json.dumps(payload.selling_points, ensure_ascii=False),
                cover,
                json.dumps(w1 + w2 + w3, ensure_ascii=False),
                payload.status,
                now,
                draft_id,
            ),
        )
    return get_draft_by_id(db_path, draft_id)


def delete_draft(db_path: Path, draft_id: int) -> bool:
    with get_connection(db_path) as conn:
        linked = conn.execute(
            "SELECT COUNT(*) FROM published_listings WHERE draft_id = ?",
            (draft_id,),
        ).fetchone()[0]
        if int(linked) > 0:
            raise ValueError("该草稿已关联线上商品链接，无法直接删除")
        cur = conn.execute("DELETE FROM listing_drafts WHERE id = ?", (draft_id,))
        return cur.rowcount > 0
