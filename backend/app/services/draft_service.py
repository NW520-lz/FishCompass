"""AI settings, readiness validation, and listing draft generation & CRUD."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from uuid import uuid4

from app.api_errors import ApiError, response_timestamp
from app.adapters.copywriter_base import (
    CopywriterAdapter,
    DraftGenerationInput,
    SENSITIVE_REPLACEMENTS,
    scan_and_sanitize_sensitive_words,
)
from app.adapters.openai_copywriter import LocalTemplateCopywriter, OpenAICompatibleCopywriter
from app.db import get_connection, json_loads_list, utc_now_iso
from app.schemas import (
    AiSettingsOut,
    AiSettingsUpdate,
    DraftCreateRequest,
    DraftGenerateV1,
    DraftOut,
    DraftRevisionCreateV1,
    DraftUpdateRequest,
    ModelOfferV1,
)
from app.services.draft_agent_service import build_xianyu_agent_context
from app.services.ingestion_service import get_latest_success_run, model_evidence_rows
from app.services.jobs_service import Finalize, Job, JobQueue, json_payload, request_fingerprint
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


def configured_copywriter(db_path: Path) -> CopywriterAdapter:
    base_url, api_key, model_name, temperature = _get_raw_ai_config(db_path)
    if not api_key.strip():
        return LocalTemplateCopywriter()
    return OpenAICompatibleCopywriter(
        base_url=base_url, api_key=api_key, model_name=model_name, temperature=temperature,
    )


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

    generated = (copywriter or configured_copywriter(db_path)).generate(payload)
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
        snapshot_draft(conn, draft_id)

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
        snapshot_draft(conn, draft_id)

    created = get_draft_by_id(db_path, draft_id)
    assert created is not None
    return created


def update_draft(db_path: Path, draft_id: int, payload: DraftUpdateRequest) -> DraftOut | None:
    title, w1 = scan_and_sanitize_sensitive_words(payload.title.strip())
    body, w2 = scan_and_sanitize_sensitive_words(payload.body.strip())
    cover, w3 = scan_and_sanitize_sensitive_words(payload.cover_layout_notes.strip())
    now = utc_now_iso()

    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        revision = current_draft_revision(conn, draft_id)
        if revision is None:
            return None
        offer_id = revision["offer_revision_id"]
        price = payload.price_display.strip()
        if offer_id is not None:
            facts = ModelOfferV1.model_validate_json(conn.execute(
                "SELECT offer_json FROM model_offer_revisions WHERE id = ?", (offer_id,),
            ).fetchone()["offer_json"])
            title = payload.title.strip()
            body = append_delivery_facts(payload.body.strip(), facts)
            price = display_price(facts)
            cover = payload.cover_layout_notes.strip()
            draft = get_draft_revision(conn, revision["id"])
            model_name = require_model(conn, draft["model_id"])["name"]
            validate_edited_copy(
                facts, title, strip_delivery_facts(body, facts), *payload.selling_points, cover,
                model_name=model_name,
            )
            w1 = ["标题和营销表达需人工核对后再发布"]
            w2 = w3 = []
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
                price,
                body,
                json.dumps(payload.selling_points, ensure_ascii=False),
                cover,
                json.dumps(w1 + w2 + w3, ensure_ascii=False),
                payload.status,
                now,
                draft_id,
            ),
        )
        snapshot_draft(conn, draft_id, offer_id=offer_id, evidence_run_id=revision["evidence_run_id"])
    return get_draft_by_id(db_path, draft_id)


def delete_draft(db_path: Path, draft_id: int) -> bool:
    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        linked = conn.execute(
            "SELECT COUNT(*) FROM published_listings WHERE draft_id = ?",
            (draft_id,),
        ).fetchone()[0]
        if int(linked) > 0:
            raise ValueError("该草稿已关联线上商品链接，无法直接删除")
        cur = conn.execute("DELETE FROM listing_drafts WHERE id = ?", (draft_id,))
        return cur.rowcount > 0


def current_offer(conn: sqlite3.Connection, model_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM model_offer_revisions WHERE model_id = ? ORDER BY sequence DESC LIMIT 1",
        (model_id,),
    ).fetchone()


def offer_missing(offer: ModelOfferV1) -> dict[str, str]:
    fields = {
        "capabilities": bool(offer.capabilities) and all(offer.capabilities),
        "price_fen": offer.price_fen is not None,
        "billing_unit": bool(offer.billing_unit),
        "delivery_method": bool(offer.delivery_method),
        "usage_limits": bool(offer.usage_limits),
        "after_sales": bool(offer.after_sales),
        "publication_requirements_confirmed": offer.publication_requirements_confirmed,
    }
    return {field: "请确认并填写" for field, present in fields.items() if not present}


def require_model(conn: sqlite3.Connection, model_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM monitored_models WHERE id = ?", (model_id,)).fetchone()
    if row is None:
        raise ApiError(404, "model_not_found", "模型不存在")
    return row


def get_offer(db_path: Path, model_id: int) -> dict:
    with get_connection(db_path) as conn:
        conn.execute("BEGIN")
        require_model(conn, model_id)
        row = current_offer(conn, model_id)
    if row is None:
        return {"offer": None, "offer_revision_id": None, "offer_complete": False}
    offer = ModelOfferV1.model_validate_json(row["offer_json"])
    return {
        "offer": offer.model_dump(), "offer_revision_id": row["id"],
        "offer_complete": not offer_missing(offer), "created_at": row["created_at"],
    }


def save_offer(db_path: Path, model_id: int, offer: ModelOfferV1) -> dict:
    revision_id, now = uuid4().hex, utc_now_iso()
    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        require_model(conn, model_id)
        conn.execute(
            "INSERT INTO model_offer_revisions (id, model_id, offer_json, created_at) VALUES (?, ?, ?, ?)",
            (revision_id, model_id, offer.model_dump_json(), now),
        )
    return {
        "offer": offer.model_dump(), "offer_revision_id": revision_id,
        "offer_complete": not offer_missing(offer), "created_at": now,
    }


def require_current_offer(
    conn: sqlite3.Connection, model_id: int, offer_revision_id: str,
) -> tuple[sqlite3.Row, ModelOfferV1]:
    model = require_model(conn, model_id)
    if not model["is_integrated"]:
        raise ApiError(409, "model_not_connected", "模型尚未接入")
    row = current_offer(conn, model_id)
    if row is None or row["id"] != offer_revision_id:
        raise ApiError(409, "offer_revision_conflict", "请保存并使用当前交付方案")
    offer = ModelOfferV1.model_validate_json(row["offer_json"])
    missing = offer_missing(offer)
    if missing:
        raise ApiError(422, "offer_incomplete", "请补全交付方案并确认发布条件", missing)
    return model, offer


def require_evidence(conn: sqlite3.Connection, model_id: int, evidence_id: str) -> list[sqlite3.Row]:
    if not evidence_id.isascii() or not evidence_id.isdecimal() or not 0 < int(evidence_id) < 2**63:
        raise ApiError(404, "evidence_not_found", "找不到该模型的市场证据")
    run = conn.execute(
        """
        SELECT id FROM collection_runs
        WHERE id = ? AND is_demo = 0 AND status = 'success' AND replayed_run_id IS NULL
        """,
        (int(evidence_id),),
    ).fetchone()
    if run is not None:
        rows = model_evidence_rows(conn, run_id=run["id"], model_id=model_id, after_id=0, limit=200)
        if rows:
            return rows
    raise ApiError(404, "evidence_not_found", "找不到该模型的市场证据")


def request_draft(
    queue: JobQueue, model_id: int, payload: DraftGenerateV1, key: str | None,
) -> str:
    route = f"/api/v1/models/{model_id}/drafts"
    job_payload = {**payload.model_dump(), "model_id": model_id}
    fingerprint = request_fingerprint(job_payload)
    with get_connection(queue.db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if key is not None:
            replay = queue.replay(conn, route=route, key=key, fingerprint=fingerprint)
            if replay is not None:
                return replay
        require_current_offer(conn, model_id, payload.offer_revision_id)
        if payload.evidence_run_id is not None:
            require_evidence(conn, model_id, payload.evidence_run_id)
        return queue.enqueue_in_transaction(
            conn, "generate_draft", job_payload, route=route, key=key, fingerprint=fingerprint,
        )


def display_price(offer: ModelOfferV1) -> str:
    assert offer.price_fen is not None
    yuan, fen = divmod(offer.price_fen, 100)
    return f"¥{yuan}.{fen:02d}"


def render_delivery_facts(offer: ModelOfferV1) -> str:
    return "\n".join([
        "支持功能：" + "、".join(offer.capabilities),
        f"售价：{display_price(offer)}（{offer.billing_unit}）",
        f"交付方式：{offer.delivery_method}",
        f"使用限制：{offer.usage_limits}",
        f"售后：{offer.after_sales}",
    ])


def strip_delivery_facts(description: str, offer: ModelOfferV1) -> str:
    facts = render_delivery_facts(offer)
    return description.removesuffix(facts).rstrip()


def append_delivery_facts(description: str, offer: ModelOfferV1) -> str:
    prefix = strip_delivery_facts(description, offer)
    facts = render_delivery_facts(offer)
    return f"{prefix}\n\n{facts}" if prefix else facts


CLAIM_RE = re.compile(
    r"[$￥¥€₽£]|\d+(?:\.\d+)?\s*(?:元|块|分(?:钱|人民币)|%|折|次|天|小时|分钟|份|tokens?\b)"
    r"|无限|不限(?:量|额|次)|永久免费|终身|包退|退款|即开即用|保证|官方授权",
    re.IGNORECASE,
)


def marketing_warnings(*suggestions: str) -> list[str]:
    warnings = []
    for suggestion in suggestions:
        if any(term in suggestion for term in SENSITIVE_REPLACEMENTS):
            warnings.append(f"请核实发布条件并修改文案：{suggestion}")
        elif CLAIM_RE.search(suggestion):
            warnings.append(f"请移除独立报价或交付承诺，按交付事实区填写：{suggestion}")
    return warnings


NEUTRAL_HEADINGS = ("接入说明", "使用说明", "交付说明", "新手配置", "服务说明")
OFFER_CLAUSE = re.compile(
    r"支持|提供|包含|承诺|保证|交付|发货|安装|退款|代办|售后|可以|可享|可用|具备|享受|赠送"
    r"|内置|赠品|包邮|开通|不限|自动|专人|即时|秒到|[无免]需"
)
OFFER_CUE = re.compile(r"^(?:支持|提供|包含|可以|可享|具备|享受)+")


HARD_FABRICATION_RE = re.compile(
    r"自动发货|秒发|秒到|上门安装|包邮|赠品|赠送|不限|无限|永久|官方授权|包退|退款"
)


def offer_phrases(offer: ModelOfferV1) -> tuple[str, ...]:
    return (*offer.capabilities, offer.delivery_method, offer.usage_limits, offer.after_sales)


def _copy_issues(
    offer: ModelOfferV1 | None, *values: str, model_name: str = "",
) -> list[str]:
    warnings: list[str] = []
    if offer is None:
        return marketing_warnings(*values)

    confirmed_phrases = {value.strip() for value in offer_phrases(offer) if value.strip()}
    phrases = {OFFER_CUE.sub("", value) for value in confirmed_phrases if OFFER_CUE.sub("", value)}
    confirmed_blob = " ".join(confirmed_phrases)
    for value in values:
        stripped = value.strip()
        if not stripped or stripped in confirmed_phrases:
            continue
        for clause in re.split(r"[，。；、！？!?;\n]+", stripped):
            clause = clause.strip()
            if not clause:
                continue
            if model_name:
                clause = clause.removeprefix(f"{model_name} ").strip()
            clause = re.sub(r"^按(?:已确认的?)?(?:交付)?方案[:：]?", "", clause).strip()
            if not clause or clause in NEUTRAL_HEADINGS or clause in confirmed_phrases or OFFER_CUE.sub("", clause) in phrases:
                continue
            clause_warnings = marketing_warnings(clause)
            if clause_warnings:
                warnings.extend(clause_warnings)
                continue
            if OFFER_CLAUSE.search(clause):
                # Allow clauses grounded in an actual confirmed offer phrase unless they introduce
                # unconfirmed high-risk fulfillment/guarantee claims.
                mentions_confirmed = any(p in clause for p in phrases if len(p) >= 2)
                bad_match = HARD_FABRICATION_RE.search(clause)
                has_unconfirmed_fab = bool(bad_match and bad_match.group(0) not in confirmed_blob)
                if mentions_confirmed and not has_unconfirmed_fab:
                    continue
                warnings.append(f"请核对交付方案并修改未确认的功能或承诺：{clause}")
    return warnings


def validate_edited_copy(
    offer: ModelOfferV1 | None, *values: str, model_name: str = "",
) -> None:
    warnings = _copy_issues(offer, *values, model_name=model_name)
    if warnings:
        raise ApiError(422, "draft_copy_needs_changes", "请修改文案中的报价、承诺或发布条件", {"copy": warnings})


def prepare_draft(
    db_path: Path, job: Job, *, copywriter: CopywriterAdapter | None = None,
) -> Finalize:
    model_id = job.payload["model_id"]
    offer_id = job.payload["offer_revision_id"]
    evidence_id = job.payload["evidence_run_id"]
    with get_connection(db_path) as conn:
        conn.execute("BEGIN")
        model, offer = require_current_offer(conn, model_id, offer_id)
        evidence = require_evidence(conn, model_id, evidence_id) if evidence_id else []

    aliases = json_loads_list(model["aliases_json"])
    agent_ctx = build_xianyu_agent_context(
        db_path,
        model_id,
        model_name=model["name"],
        model_aliases=aliases,
        offer=offer,
        evidence_rows=evidence,
    )

    title_options = tuple(f"{model['name']} {heading}" for heading in NEUTRAL_HEADINGS)
    angle = job.payload["angle"]
    if angle in NEUTRAL_HEADINGS:
        title_options += (f"{title_options[0]}｜{angle}",)
    else:
        title_options += (title_options[0],)
    point_options = (*NEUTRAL_HEADINGS, *offer_phrases(offer))
    payload = DraftGenerationInput(
        model_name=model["name"],
        model_aliases=aliases,
        category=model["category"],
        supported_features="、".join(offer.capabilities),
        billing_unit=offer.billing_unit,
        price_tiers=display_price(offer),
        usage_limits=offer.usage_limits,
        delivery_method=offer.delivery_method,
        after_sales_policy=offer.after_sales,
        top_keywords=agent_ctx["top_keywords"],
        selling_points=agent_ctx["selling_points"],
        price_band_summary=agent_ctx["price_band_summary"],
        competitor_titles=agent_ctx["competitor_titles"],
        playbook_rules=agent_ctx["playbook_rules"],
        trial_winners=agent_ctx["trial_winners"],
        trial_weak=agent_ctx["trial_weak"],
        angle_hint=angle,
        marketing_only=True,
        allowed_titles=title_options,
        allowed_selling_points=point_options,
    )
    try:
        generated = (copywriter or configured_copywriter(db_path)).generate(payload)
    except Exception as exc:
        raise ApiError(503, "copywriter_unavailable", "文案生成服务暂不可用，请检查配置后重试") from exc

    warnings: list[str] = list(generated.compliance_warnings)
    raw_title = generated.title.strip()
    if not raw_title or _copy_issues(offer, raw_title, model_name=model["name"]):
        if raw_title:
            warnings.append(f"请删改未确认的文案建议：{raw_title}")
        title = title_options[0]
    else:
        title = raw_title[:30]

    suggestions: list[str] = []
    for point in generated.selling_points[:50]:
        cleaned_point = point.strip()
        if not cleaned_point:
            continue
        if _copy_issues(offer, cleaned_point, model_name=model["name"]):
            warnings.append(f"请删改未确认的文案建议：{cleaned_point}")
        elif cleaned_point not in suggestions:
            suggestions.append(cleaned_point)

    safe_body_lines: list[str] = []
    raw_marketing_body = strip_delivery_facts(generated.body.strip(), offer)
    for line in raw_marketing_body.splitlines():
        cleaned_line = line.strip()
        if not cleaned_line:
            continue
        if _copy_issues(offer, cleaned_line, model_name=model["name"]):
            warnings.append(f"请删改未确认的文案建议：{cleaned_line}")
        else:
            safe_body_lines.append(cleaned_line)
    final_body = append_delivery_facts("\n".join(safe_body_lines), offer)

    safe_cover_lines: list[str] = []
    for line in generated.cover_layout_notes.strip().splitlines():
        cleaned_line = line.strip()
        if not cleaned_line:
            continue
        if not _copy_issues(offer, cleaned_line, model_name=model["name"]):
            safe_cover_lines.append(cleaned_line)
    final_cover_notes = "\n".join(safe_cover_lines)

    warnings.append("标题和营销表达需人工核对后再发布")

    def finalize(conn: sqlite3.Connection) -> dict:
        require_current_offer(conn, model_id, offer_id)
        if evidence_id is not None:
            require_evidence(conn, model_id, evidence_id)
        now = utc_now_iso()
        count = conn.execute("SELECT COUNT(*) FROM listing_drafts WHERE model_id = ?", (model_id,)).fetchone()[0]
        draft_id = conn.execute(
            """
            INSERT INTO listing_drafts (
                model_id, version_label, title, price_display, body, selling_points_json,
                cover_layout_notes, generator_source, compliance_warnings_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                model_id, f"v{count + 1}", title[:30], display_price(offer), final_body,
                json_payload(suggestions), final_cover_notes, generated.generator_source,
                json_payload(warnings), now, now,
            ),
        ).lastrowid
        revision_id = snapshot_draft(
            conn, draft_id, offer_id=offer_id, evidence_run_id=int(evidence_id) if evidence_id else None,
        )
        return {"draft_id": str(draft_id), "revision_id": revision_id}

    return finalize


def snapshot_draft(
    conn: sqlite3.Connection, draft_id: int, *,
    offer_id: str | None = None, evidence_run_id: int | None = None,
) -> str:
    revision_id = uuid4().hex
    conn.execute(
        """
        INSERT INTO listing_draft_revisions (
            id, draft_id, offer_revision_id, evidence_run_id, title, description, price_display,
            selling_points_json, version_label, cover_layout_notes, generator_source,
            compliance_warnings_json, created_at
        )
        SELECT ?, id, ?, ?, title, body, price_display, selling_points_json, version_label,
               cover_layout_notes, generator_source, compliance_warnings_json, updated_at
        FROM listing_drafts WHERE id = ?
        """,
        (revision_id, offer_id, evidence_run_id, draft_id),
    )
    return revision_id


def current_draft_revision(conn: sqlite3.Connection, draft_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM listing_draft_revisions WHERE draft_id = ? ORDER BY sequence DESC LIMIT 1",
        (draft_id,),
    ).fetchone()


def get_draft_revision(conn: sqlite3.Connection, revision_id: str) -> sqlite3.Row:
    """Return the exact saved version and its model ID for a publication transaction."""
    row = conn.execute(
        """
        SELECT r.*, d.model_id, d.status
        FROM listing_draft_revisions r JOIN listing_drafts d ON d.id = r.draft_id
        WHERE r.id = ?
        """,
        (revision_id,),
    ).fetchone()
    if row is None:
        raise ApiError(404, "draft_revision_not_found", "草稿修订不存在")
    return row


def revision_out(row: sqlite3.Row) -> dict:
    return {
        "draft_id": str(row["draft_id"]), "revision_id": row["id"],
        "offer_revision_id": row["offer_revision_id"],
        "evidence_run_id": str(row["evidence_run_id"]) if row["evidence_run_id"] is not None else None,
        "title": row["title"], "description": row["description"], "price_display": row["price_display"],
        "selling_points": json_loads_list(row["selling_points_json"]), "version_label": row["version_label"],
        "cover_layout_notes": row["cover_layout_notes"], "generator_source": row["generator_source"],
        "compliance_warnings": json_loads_list(row["compliance_warnings_json"]),
        "created_at": response_timestamp(row["created_at"]),
    }


def read_draft(db_path: Path, draft_id: int, revision_id: str | None) -> dict:
    with get_connection(db_path) as conn:
        conn.execute("BEGIN")
        latest = current_draft_revision(conn, draft_id)
        if latest is None:
            raise ApiError(404, "draft_not_found", "草稿不存在")
        if revision_id is not None:
            revision = get_draft_revision(conn, revision_id)
            if revision["draft_id"] != draft_id:
                raise ApiError(404, "draft_revision_not_found", "草稿修订不存在")
            return revision_out(revision)
        revisions = conn.execute(
            "SELECT * FROM listing_draft_revisions WHERE draft_id = ? ORDER BY sequence",
            (draft_id,),
        ).fetchall()
    return {
        **revision_out(latest), "latest_revision_id": latest["id"],
        "initial_revision_id": revisions[0]["id"], "revisions": [revision_out(row) for row in revisions],
    }


def model_drafts(db_path: Path, model_id: int) -> list[dict]:
    with get_connection(db_path) as conn:
        conn.execute("BEGIN")
        require_model(conn, model_id)
        rows = conn.execute(
            """
            SELECT r.*, (
                SELECT first.id FROM listing_draft_revisions first
                WHERE first.draft_id = d.id ORDER BY first.sequence LIMIT 1
            ) AS initial_revision_id
            FROM listing_drafts d JOIN listing_draft_revisions r ON r.sequence = (
                SELECT MAX(latest.sequence) FROM listing_draft_revisions latest WHERE latest.draft_id = d.id
            )
            WHERE d.model_id = ?
            ORDER BY d.updated_at DESC, d.id DESC
            """,
            (model_id,),
        ).fetchall()
    return [{
        **revision_out(row), "latest_revision_id": row["id"], "initial_revision_id": row["initial_revision_id"],
    } for row in rows]


def save_draft_revision(
    db_path: Path, draft_id: int, payload: DraftRevisionCreateV1, key: str | None,
) -> dict:
    fingerprint = request_fingerprint(payload.model_dump())
    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if key is not None:
            replay = conn.execute(
                "SELECT * FROM draft_revision_idempotency WHERE draft_id = ? AND key = ?",
                (draft_id, key),
            ).fetchone()
            if replay is not None:
                if replay["fingerprint"] != fingerprint:
                    raise ApiError(409, "idempotency_conflict", "此幂等键已用于不同的请求")
                return revision_out(get_draft_revision(conn, replay["revision_id"]))
        latest = current_draft_revision(conn, draft_id)
        if latest is None:
            raise ApiError(404, "draft_not_found", "草稿不存在")
        if latest["id"] != payload.base_revision_id:
            raise ApiError(409, "draft_revision_conflict", "请以最新修订为底稿保存")

        offer_id = latest["offer_revision_id"]
        description = payload.description
        if offer_id is not None:
            row = conn.execute("SELECT offer_json FROM model_offer_revisions WHERE id = ?", (offer_id,)).fetchone()
            offer = ModelOfferV1.model_validate_json(row["offer_json"])
            description = strip_delivery_facts(description, offer)
        draft = get_draft_revision(conn, latest["id"])
        model_name = require_model(conn, draft["model_id"])["name"]
        validate_edited_copy(
            offer if offer_id is not None else None, payload.title, description, *payload.selling_points,
            model_name=model_name,
        )
        if offer_id is not None:
            description = append_delivery_facts(description, offer)
        warnings = ["标题和营销表达需人工核对后再发布"]
        conn.execute(
            """
            UPDATE listing_drafts SET title = ?, body = ?, selling_points_json = ?,
                compliance_warnings_json = ?, updated_at = ? WHERE id = ?
            """,
            (
                payload.title, description, json_payload(payload.selling_points),
                json_payload(warnings), utc_now_iso(), draft_id,
            ),
        )
        revision_id = snapshot_draft(
            conn, draft_id, offer_id=offer_id, evidence_run_id=latest["evidence_run_id"],
        )
        if key is not None:
            conn.execute(
                "INSERT INTO draft_revision_idempotency VALUES (?, ?, ?, ?)",
                (draft_id, key, fingerprint, revision_id),
            )
        return revision_out(get_draft_revision(conn, revision_id))
