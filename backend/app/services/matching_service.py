"""Model CRUD, readiness check, and keyword/alias matching to product observations."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from app.db import get_connection, json_loads_list, utc_now_iso
from app.schemas import ModelCreate, ModelOut, ModelReadinessOut, ModelUpdate, ProductObservationOut
from app.services.ingestion_service import _row_to_observation


def evaluate_model_readiness(row: sqlite3.Row | dict) -> ModelReadinessOut:
    """Verify whether a model is integrated and has all confirmed details needed to draft."""
    is_integrated = bool(row["is_integrated"])
    missing: list[str] = []
    if not is_integrated:
        missing.append("我方尚未接入该模型（未接入仅观察）")

    required_text_fields = (
        ("supported_features", "支持功能"),
        ("billing_unit", "计费单位"),
        ("price_tiers", "售价档位"),
        ("usage_limits", "使用限制"),
        ("delivery_method", "交付方式"),
        ("after_sales_policy", "售后规则"),
    )
    for col, label in required_text_fields:
        if not str(row[col] or "").strip():
            missing.append(label)

    if not bool(row["category_permission_confirmed"]):
        missing.append("闲鱼类目发布权限确认")
    if not bool(row["resale_eligibility_confirmed"]):
        missing.append("上游转售/销售资格确认")

    return ModelReadinessOut(
        ready=len(missing) == 0,
        is_integrated=is_integrated,
        missing_items=missing,
    )


def row_to_model(row: sqlite3.Row) -> ModelOut:
    return ModelOut(
        id=row["id"],
        name=row["name"],
        category=row["category"],
        aliases=json_loads_list(row["aliases_json"]),
        keywords=json_loads_list(row["keywords_json"]),
        is_integrated=bool(row["is_integrated"]),
        supported_features=row["supported_features"],
        billing_unit=row["billing_unit"],
        price_tiers=row["price_tiers"],
        usage_limits=row["usage_limits"],
        delivery_method=row["delivery_method"],
        after_sales_policy=row["after_sales_policy"],
        category_permission_confirmed=bool(row["category_permission_confirmed"]),
        resale_eligibility_confirmed=bool(row["resale_eligibility_confirmed"]),
        notes=row["notes"],
        readiness=evaluate_model_readiness(row),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def list_models(db_path: Path) -> list[ModelOut]:
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM monitored_models ORDER BY id ASC").fetchall()
    return [row_to_model(r) for r in rows]


def get_model_by_id(db_path: Path, model_id: int) -> ModelOut | None:
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM monitored_models WHERE id = ?", (model_id,)).fetchone()
    return row_to_model(row) if row is not None else None


def create_model(db_path: Path, payload: ModelCreate) -> ModelOut:
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        existing = conn.execute(
            "SELECT id FROM monitored_models WHERE LOWER(name) = LOWER(?)",
            (payload.name,),
        ).fetchone()
        if existing is not None:
            raise ValueError(f"模型「{payload.name}」已存在")

        cursor = conn.execute(
            """
            INSERT INTO monitored_models (
                name, category, aliases_json, keywords_json, is_integrated,
                supported_features, billing_unit, price_tiers, usage_limits,
                delivery_method, after_sales_policy,
                category_permission_confirmed, resale_eligibility_confirmed,
                notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.name,
                payload.category,
                json.dumps(payload.aliases, ensure_ascii=False),
                json.dumps(payload.keywords, ensure_ascii=False),
                1 if payload.is_integrated else 0,
                payload.supported_features.strip(),
                payload.billing_unit.strip(),
                payload.price_tiers.strip(),
                payload.usage_limits.strip(),
                payload.delivery_method.strip(),
                payload.after_sales_policy.strip(),
                1 if payload.category_permission_confirmed else 0,
                1 if payload.resale_eligibility_confirmed else 0,
                payload.notes.strip(),
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM monitored_models WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return row_to_model(row)


def update_model(db_path: Path, model_id: int, payload: ModelUpdate) -> ModelOut | None:
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        existing = conn.execute("SELECT * FROM monitored_models WHERE id = ?", (model_id,)).fetchone()
        if existing is None:
            return None

        duplicate = conn.execute(
            "SELECT id FROM monitored_models WHERE LOWER(name) = LOWER(?) AND id != ?",
            (payload.name, model_id),
        ).fetchone()
        if duplicate is not None:
            raise ValueError(f"模型名称「{payload.name}」已被其他记录占用")

        conn.execute(
            """
            UPDATE monitored_models
            SET name = ?,
                category = ?,
                aliases_json = ?,
                keywords_json = ?,
                is_integrated = ?,
                supported_features = ?,
                billing_unit = ?,
                price_tiers = ?,
                usage_limits = ?,
                delivery_method = ?,
                after_sales_policy = ?,
                category_permission_confirmed = ?,
                resale_eligibility_confirmed = ?,
                notes = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                payload.name,
                payload.category,
                json.dumps(payload.aliases, ensure_ascii=False),
                json.dumps(payload.keywords, ensure_ascii=False),
                1 if payload.is_integrated else 0,
                payload.supported_features.strip(),
                payload.billing_unit.strip(),
                payload.price_tiers.strip(),
                payload.usage_limits.strip(),
                payload.delivery_method.strip(),
                payload.after_sales_policy.strip(),
                1 if payload.category_permission_confirmed else 0,
                1 if payload.resale_eligibility_confirmed else 0,
                payload.notes.strip(),
                now,
                model_id,
            ),
        )
        row = conn.execute("SELECT * FROM monitored_models WHERE id = ?", (model_id,)).fetchone()
    return row_to_model(row)


def delete_model(db_path: Path, model_id: int) -> bool:
    with get_connection(db_path) as conn:
        cur = conn.execute("DELETE FROM monitored_models WHERE id = ?", (model_id,))
        return cur.rowcount > 0


def model_identity_terms(model: ModelOut) -> list[str]:
    """Return model name + aliases used to classify which model a listing sells.

    Search keywords (`model.keywords`) expand sample collection scope and are
    deliberately excluded from model identity classification.
    """
    seen: set[str] = set()
    terms: list[str] = []
    for raw in [model.name, *model.aliases]:
        cleaned = raw.strip().lower()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            terms.append(cleaned)
    return terms


def observation_matches_model(obs: ProductObservationOut, terms: list[str]) -> bool:
    title_low = obs.title.lower()
    return any(term in title_low for term in terms)


def match_observations_to_model(
    observations: list[ProductObservationOut],
    model: ModelOut,
) -> list[ProductObservationOut]:
    """Return deduplicated observations matching a model's name or aliases in title."""
    terms = model_identity_terms(model)
    by_item: dict[str, ProductObservationOut] = {}
    for obs in observations:
        if obs.item_id in by_item:
            continue
        if observation_matches_model(obs, terms):
            by_item[obs.item_id] = obs
    return list(by_item.values())


def get_run_observations(db_path: Path, run_id: int) -> list[ProductObservationOut]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM product_observations WHERE run_id = ? ORDER BY id ASC",
            (run_id,),
        ).fetchall()
    return [_row_to_observation(r) for r in rows]
