"""Model CRUD, readiness check, and keyword/alias matching to product observations."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable
from pathlib import Path
from unicodedata import name as unicode_name, normalize

from app.api_errors import ApiError
from app.db import get_connection, json_loads_list, utc_now_iso
from app.schemas import (
    ModelCreate, ModelCreateV1, ModelOut, ModelOutV1, ModelPatchV1, ModelReadinessOut,
    ModelUpdate, ProductObservationOut,
)
from app.services.normalization import normalize_term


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
        monitoring_enabled=bool(row["monitoring_enabled"]),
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


def _directory_values(payload: ModelCreateV1 | ModelPatchV1) -> dict:
    values = payload.model_dump(exclude_unset=isinstance(payload, ModelPatchV1))
    if "category" in values and values["category"] == "video_generation":
        values["category"] = "video"
    if "integration_status" in values:
        values["is_integrated"] = values.pop("integration_status") == "connected"
    return values


def model_out_v1(model: ModelOut, *, offer_complete: bool = False) -> ModelOutV1:
    return ModelOutV1(
        id=str(model.id),
        name=model.name,
        category="video_generation" if model.category == "video" else model.category,
        aliases=model.aliases,
        keywords=model.keywords,
        monitoring_enabled=model.monitoring_enabled,
        integration_status="connected" if model.is_integrated else "not_connected",
        offer_complete=offer_complete,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def _clean_directory_values(values: dict) -> dict:
    values["name"] = " ".join(normalize("NFKC", values["name"]).split())
    if not values["name"]:
        raise ApiError(422, "validation_error", "模型名称不能为空", {"name": "required"})
    if len(values["name"]) > 120:
        raise ApiError(422, "validation_error", "模型名称最多 120 个字符", {"name": "max_length"})
    for field in ("aliases", "keywords"):
        unique = {}
        for value in values[field]:
            if key := normalize_term(value):
                unique.setdefault(key, " ".join(normalize("NFKC", value).split()))
        values[field] = list(unique.values())
    if values["monitoring_enabled"] and not values["keywords"]:
        raise ApiError(422, "validation_error", "启用监控至少需要一个监控词", {"keywords": "required"})
    return values


def _check_identity_conflict(
    conn: sqlite3.Connection, payload: ModelCreate | ModelUpdate, *, existing: sqlite3.Row | None = None,
) -> None:
    terms = {normalize_term(value) for value in (payload.name, *payload.aliases)} - {""}
    model_id = existing["id"] if existing is not None else None
    if existing is not None:
        original = (existing["name"], *json_loads_list(existing["aliases_json"]))
        terms -= {normalize_term(value) for value in original}
        if payload.name != existing["name"]:
            terms.add(normalize_term(payload.name))
    if not terms:
        return
    rows = conn.execute("SELECT id, name, aliases_json FROM monitored_models")
    for row in rows:
        if row["id"] == model_id:
            continue
        other = {normalize_term(value) for value in (row["name"], *json_loads_list(row["aliases_json"]))}
        if terms & other:
            raise ValueError(f"模型名称或别名已被「{row['name']}」占用")


def create_model(db_path: Path, payload: ModelCreate | ModelCreateV1) -> ModelOut:
    if isinstance(payload, ModelCreateV1):
        payload = ModelCreate(**_clean_directory_values(_directory_values(payload)))
    if payload.monitoring_enabled and not any(map(normalize_term, payload.keywords)):
        raise ValueError("启用监控至少需要一个监控词")
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        _check_identity_conflict(conn, payload)
        cursor = conn.execute(
            """
            INSERT INTO monitored_models (
                name, category, aliases_json, keywords_json, is_integrated, monitoring_enabled,
                supported_features, billing_unit, price_tiers, usage_limits,
                delivery_method, after_sales_policy,
                category_permission_confirmed, resale_eligibility_confirmed,
                notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.name,
                payload.category,
                json.dumps(payload.aliases, ensure_ascii=False),
                json.dumps(payload.keywords, ensure_ascii=False),
                int(payload.is_integrated),
                int(payload.monitoring_enabled),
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


def update_model(db_path: Path, model_id: int, payload: ModelUpdate | ModelPatchV1) -> ModelOut | None:
    now = utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT * FROM monitored_models WHERE id = ?", (model_id,)).fetchone()
        if existing is None:
            return None
        if isinstance(payload, ModelPatchV1):
            values = row_to_model(existing).model_dump()
            values.update(_directory_values(payload))
            payload = ModelUpdate(**_clean_directory_values(values))
        elif "monitoring_enabled" not in payload.model_fields_set:
            payload = payload.model_copy(update={"monitoring_enabled": bool(existing["monitoring_enabled"])})
        if payload.monitoring_enabled and not any(map(normalize_term, payload.keywords)):
            raise ValueError("启用监控至少需要一个监控词")
        _check_identity_conflict(conn, payload, existing=existing)

        conn.execute(
            """
            UPDATE monitored_models
            SET name = ?,
                category = ?,
                aliases_json = ?,
                keywords_json = ?,
                is_integrated = ?,
                monitoring_enabled = ?,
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
                int(payload.is_integrated),
                int(payload.monitoring_enabled),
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
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute(
            """
            SELECT 1 FROM run_model_observations WHERE model_id = ?
            UNION ALL
            SELECT 1 FROM jobs
            JOIN json_each(jobs.payload_json, '$.batch.model_snapshot') AS snapshot
            WHERE jobs.kind IN ('import', 'capture') AND jobs.status IN ('queued', 'running')
                AND json_extract(snapshot.value, '$.model_id') = ?
            LIMIT 1
            """,
            (model_id, model_id),
        ).fetchone() is not None:
            raise ValueError("此模型已被批次快照或证据引用")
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
    from app.services.ingestion_service import _row_to_observation

    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM product_observations WHERE run_id = ? ORDER BY id ASC",
            (run_id,),
        ).fetchall()
    return [_row_to_observation(r) for r in rows]



def snapshot_model_directory(conn: sqlite3.Connection) -> list[dict]:
    """Capture identity and search settings together in the enqueue transaction."""
    return [
        {
            "model_id": row["id"],
            "terms": list(dict.fromkeys(filter(None, map(normalize_term, (
                row["name"], *json_loads_list(row["aliases_json"]),
            ))))),
            "keywords": json_loads_list(row["keywords_json"]),
            "monitoring_enabled": bool(row["monitoring_enabled"]),
        }
        for row in conn.execute("SELECT * FROM monitored_models ORDER BY id")
    ]


def enabled_search_terms(snapshot: list[dict]) -> dict[str, str]:
    """Map normalized enabled search terms to their configured spellings."""
    terms = {}
    for model in snapshot:
        if model["monitoring_enabled"]:
            for word in model["keywords"]:
                if key := normalize_term(word):
                    terms.setdefault(key, word)
    return terms


def _token_character(char: str) -> bool:
    return char == "_" or char.isnumeric() or (
        char.isalpha() and not unicode_name(char, "").startswith(("CJK", "HIRAGANA", "KATAKANA", "HANGUL"))
    )


def _within_token(title: str, index: int, step: int) -> bool:
    if not 0 <= index < len(title):
        return False
    char = title[index]
    if _token_character(char):
        return True
    neighbor = index + step
    return char in "-.+" and 0 <= neighbor < len(title) and _token_character(title[neighbor])


def compile_title_classifier(snapshot: list[dict]) -> Callable[[str], set[int]]:
    """Build a classifier for one fixed directory snapshot."""
    rules = [
        (model["model_id"], term, re.compile(r"(?=" + re.escape(term) + r")"))
        for model in snapshot
        for term in model["terms"]
    ]

    def classify(title: str) -> set[int]:
        title = normalize_term(title)
        candidates = []
        for model_id, term, pattern in rules:
            for match in pattern.finditer(title):
                start = match.start()
                end = start + len(term)
                if _token_character(term[0]) and _within_token(title, start - 1, -1):
                    continue
                if _token_character(term[-1]) and _within_token(title, end, 1):
                    continue
                candidates.append((start, end, model_id))
        occupied: list[tuple[int, int]] = []
        models: set[int] = set()
        for start, end, model_id in sorted(candidates, key=lambda hit: (hit[0] - hit[1], hit[0], hit[2])):
            if any(start < upper and end > lower for lower, upper in occupied):
                continue
            occupied.append((start, end))
            models.add(model_id)
        return models

    return classify



def model_id_number(value: str) -> int:
    if not value.isascii() or not value.isdecimal() or len(value) > 19 or not 0 < int(value) < 2**63:
        raise ApiError(404, "model_not_found", "模型不存在")
    return int(value)
