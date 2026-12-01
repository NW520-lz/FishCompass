"""Xianyu Draft Agent intelligence: competitor mining, traffic strategy advice, and evolving playbook."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from openai import OpenAI

from app.api_errors import ApiError, response_timestamp
from app.db import get_connection, json_loads_list, utc_now_iso
from app.schemas import (
    HotKeywordOutV1,
    LearningSummaryOutV1,
    ModelOfferV1,
    PlaybookEvolveOutV1,
    PlaybookRuleCreateV1,
    PlaybookRuleOutV1,
    StrategyRecommendationOutV1,
    TopCompetitorOutV1,
    TrafficDirectionOutV1,
    TrialPatternOutV1,
)
from app.services.ingestion_service import model_evidence_rows
from app.services.normalization import normalize_term

# Blacklisted Xianyu risky/spam phrases never recommended to the Draft Agent.
KEYWORD_BLACKLIST: tuple[str, ...] = (
    "代充", "充值", "账号", "租号", "共享号", "破解", "翻墙", "梯子", "免翻",
    "外网", "科学上网", "微信", "vx", "加v", "私聊", "拍下", "秒发", "包售后",
    "白嫖", "无限", "免费", "永久", "套路", "渠道", "售出不退", "无二次", "发货",
    "福利", "核心王炸", "新时代", "红旗", "红圆", "钉子",
)
GENERIC_TERMS: frozenset[str] = frozenset({
    "教程", "资料", "合集", "全套", "课程", "模板", "使用", "支持", "提供",
    "闲鱼", "全新", "链接", "咨询", "体验", "功能", "服务", "说明", "产品",
    "信息", "方法", "操作", "基础", "简单", "完整", "新一代", "普通人", "快速",
    "可以", "都能", "随时", "可用", "高效", "稳定", "常规", "部分", "模块",
})
DOMAIN_PHRASES: tuple[str, ...] = (
    "AI视频生成", "视频生成", "短视频", "漫剧分镜", "AI影视", "分镜",
    "高并发", "不排队", "多任务", "人脸生成", "参考图", "参考视频", "参考音频",
    "图生视频", "文生视频", "满血版", "低延迟", "高清", "4K", "无水印",
    "兑换码", "秘钥", "按条计费", "按量计费", "API接口", "官转", "直连",
    "手机端", "电脑端", "提示词", "电商素材", "自媒体", "剪辑",
)
_ALNUM_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[\s.-]?\d+(?:\.\d+)?)?")
_CN_RUN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
_ZH_MIXED_DIGIT_RE = re.compile(r"[\u4e00-\u9fff]\d|\d[\u4e00-\u9fff]")


@dataclass(slots=True)
class CompetitorSignals:
    evidence_run_id: str | None
    evidence_source_name: str | None
    sample_count: int
    price_band_summary: str
    price_positioning: str
    hot_keywords: list[HotKeywordOutV1]
    top_competitors: list[TopCompetitorOutV1]
    competitor_titles: list[str]
    selling_point_hints: list[str]


def _require_model_row(conn: sqlite3.Connection, model_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM monitored_models WHERE id = ?", (model_id,)).fetchone()
    if row is None:
        raise ApiError(404, "model_not_found", "模型不存在")
    return row


def _current_offer_obj(conn: sqlite3.Connection, model_id: int) -> ModelOfferV1 | None:
    row = conn.execute(
        "SELECT offer_json FROM model_offer_revisions WHERE model_id = ? ORDER BY sequence DESC LIMIT 1",
        (model_id,),
    ).fetchone()
    if row is None:
        return None
    return ModelOfferV1.model_validate_json(row["offer_json"])


def _resolve_market_evidence(
    conn: sqlite3.Connection,
    model_id: int,
    evidence_run_id: str | None,
) -> tuple[str | None, str | None, list[sqlite3.Row]]:
    if evidence_run_id is not None:
        if not evidence_run_id.isascii() or not evidence_run_id.isdecimal() or not 0 < int(evidence_run_id) < 2**63:
            raise ApiError(404, "evidence_not_found", "找不到该模型的市场证据")
        run = conn.execute(
            """
            SELECT id, source FROM collection_runs
            WHERE id = ? AND is_demo = 0 AND status = 'success' AND replayed_run_id IS NULL
            """,
            (int(evidence_run_id),),
        ).fetchone()
        if run is None:
            raise ApiError(404, "evidence_not_found", "找不到该模型的市场证据")
        rows = model_evidence_rows(conn, run_id=run["id"], model_id=model_id, after_id=0, limit=200)
        if not rows:
            raise ApiError(404, "evidence_not_found", "找不到该模型的市场证据")
        return str(run["id"]), str(run["source"]), rows

    # Auto-pick the latest succeeded market run that actually has observations matched to this model
    run = conn.execute(
        """
        SELECT cr.id, cr.source
        FROM collection_runs cr
        JOIN run_model_observations rmo ON rmo.run_id = cr.id
        WHERE cr.is_demo = 0 AND cr.status = 'success' AND cr.replayed_run_id IS NULL
          AND rmo.model_id = ?
        GROUP BY cr.id
        ORDER BY COALESCE(cr.observed_at, cr.finished_at) DESC, cr.id DESC
        LIMIT 1
        """,
        (model_id,),
    ).fetchone()
    if run is None:
        return None, None, []
    rows = model_evidence_rows(conn, run_id=run["id"], model_id=model_id, after_id=0, limit=200)
    return str(run["id"]), str(run["source"]), rows


def _is_blacklisted(term: str) -> bool:
    low = term.lower()
    if low in GENERIC_TERMS or term in GENERIC_TERMS:
        return True
    return any(bad in low for bad in KEYWORD_BLACKLIST)


def _extract_candidate_terms(text: str, model_aliases: list[str]) -> set[str]:
    cleaned = re.sub(r"\[[^\]]{1,8}\]", " ", text or "")
    candidates: set[str] = set()

    # 1. Model aliases and versioned alphanumeric tokens (e.g., Seedance 2.5, GPT-4o, 30s)
    for alias in model_aliases:
        alias_clean = alias.strip()
        if len(alias_clean) >= 2 and alias_clean.lower() in cleaned.lower():
            candidates.add(alias_clean)

    for match in _ALNUM_TOKEN_RE.findall(cleaned):
        tok = re.sub(r"\s+", " ", match).strip(" .-")
        if len(tok) >= 2 and not _is_blacklisted(tok):
            candidates.add(tok)

    # 2. High-signal Xianyu AI domain phrases
    low = cleaned.lower()
    for phrase in DOMAIN_PHRASES:
        if phrase.lower() in low and not _is_blacklisted(phrase):
            candidates.add(phrase)

    # 3. 2~4 char Chinese n-grams for emergent buyer phrases
    for run in _CN_RUN_RE.findall(cleaned):
        max_n = min(4, len(run))
        for n in range(2, max_n + 1):
            for idx in range(0, len(run) - n + 1):
                gram = run[idx : idx + n]
                if _ZH_MIXED_DIGIT_RE.search(gram) or _is_blacklisted(gram):
                    continue
                candidates.add(gram)
    return candidates


def mine_competitor_signals(
    rows: list[sqlite3.Row],
    *,
    model_name: str,
    model_aliases: list[str],
    offer: ModelOfferV1 | None,
    evidence_run_id: str | None = None,
    evidence_source_name: str | None = None,
) -> CompetitorSignals:
    if not rows:
        return CompetitorSignals(
            evidence_run_id=evidence_run_id,
            evidence_source_name=evidence_source_name,
            sample_count=0,
            price_band_summary="",
            price_positioning="暂无已采集同行价格样本，可先按我方已确认方案主打功能与交付清晰度测款。",
            hot_keywords=[],
            top_competitors=[],
            competitor_titles=[],
            selling_point_hints=[],
        )

    offer_text = ""
    if offer is not None:
        offer_text = " ".join([
            *offer.capabilities,
            offer.billing_unit,
            offer.delivery_method,
            offer.usage_limits,
            offer.after_sales,
        ]).lower()

    term_items: dict[str, set[str]] = defaultdict(set)
    term_wants: dict[str, int] = defaultdict(int)
    term_display: dict[str, str] = {}
    alias_pool = [model_name, *model_aliases]

    for row in rows:
        item_id = str(row["item_id"])
        combined = f"{row['title'] or ''} {row['description'] or ''}".strip()
        wants = int(row["want_count"]) if row["want_count"] is not None else 0
        for term in _extract_candidate_terms(combined, alias_pool):
            key = normalize_term(term)
            if not key or _is_blacklisted(key):
                continue
            term_display.setdefault(key, term)
            if item_id not in term_items[key]:
                term_items[key].add(item_id)
                term_wants[key] += wants

    min_hits = 1 if len(rows) <= 2 else max(2, math.ceil(len(rows) * 0.25))
    domain_norm = {normalize_term(p) for p in DOMAIN_PHRASES}
    alias_norm = {normalize_term(a) for a in alias_pool if a.strip()}

    scored: list[tuple[str, int, int, int]] = []
    for key, hits_set in term_items.items():
        hits = len(hits_set)
        wants = term_wants[key]
        is_priority = int(key in domain_norm or key in alias_norm)
        if hits >= min_hits or (is_priority and hits >= 1) or wants >= 30:
            scored.append((key, hits, wants, is_priority))

    # Deduplicate substrings: keep more specific (longer) phrase when hits/wants are close
    scored.sort(key=lambda x: (-x[3], -x[2], -x[1], -len(term_display[x[0]]), x[0]))
    selected_keys: list[str] = []
    selected_map: dict[str, tuple[int, int]] = {}
    for key, hits, wants, _ in scored:
        disp = term_display[key]
        if any(
            disp != term_display[k] and disp in term_display[k] and selected_map[k][0] >= hits
            for k in selected_keys
        ):
            continue
        selected_keys.append(key)
        selected_map[key] = (hits, wants)
        if len(selected_keys) >= 12:
            break

    hot_keywords = [
        HotKeywordOutV1(
            term=term_display[key],
            item_hits=selected_map[key][0],
            want_weight=selected_map[key][1],
            in_offer=bool(offer_text and term_display[key].lower() in offer_text),
        )
        for key in selected_keys
    ]

    ranked_rows = sorted(
        rows,
        key=lambda r: (
            r["want_count"] is None,
            -(int(r["want_count"]) if r["want_count"] is not None else -1),
            -(int(r["view_count"]) if r["view_count"] is not None else -1),
            str(r["item_id"]),
        ),
    )
    top_competitors = [
        TopCompetitorOutV1(
            item_id=str(r["item_id"]),
            title=str(r["title"] or "").strip()[:140],
            price_fen=int(r["price_fen"]) if r["price_fen"] is not None else None,
            want_count=int(r["want_count"]) if r["want_count"] is not None else None,
            view_count=int(r["view_count"]) if r["view_count"] is not None else None,
        )
        for r in ranked_rows[:5]
    ]
    competitor_titles = [c.title for c in top_competitors if c.title]

    prices_fen = [int(r["price_fen"]) for r in rows if r["price_fen"] is not None]
    price_band_summary = f"样本标价 {min(prices_fen)} 至 {max(prices_fen)} 分" if prices_fen else ""
    if prices_fen:
        min_y, max_y = min(prices_fen) / 100, max(prices_fen) / 100
        if offer is not None and offer.price_fen is not None:
            our_y = offer.price_fen / 100
            if our_y > min_y * 2:
                price_positioning = (
                    f"同行样本标价 ¥{min_y:.2f} ~ ¥{max_y:.2f}（含低价引流链接），我方已确认售价 ¥{our_y:.2f}（{offer.billing_unit}）。"
                    "建议避免纯拼低价，主攻「稳定高并发、省心交付、售后明确」的差异化搜索词。"
                )
            else:
                price_positioning = (
                    f"同行样本标价 ¥{min_y:.2f} ~ ¥{max_y:.2f}，我方售价 ¥{our_y:.2f}（{offer.billing_unit}）处于主流竞争力区间，"
                    "可在标题突出核心型号与使用场景放大自然搜索流量。"
                )
        else:
            price_positioning = f"同行样本标价区间 ¥{min_y:.2f} ~ ¥{max_y:.2f}（共 {len(prices_fen)} 条含价样本）。"
    else:
        price_positioning = f"已匹配 {len(rows)} 条同行样本（当前样本缺少标价字段），建议重点吸收同行高频场景词与卖点结构。"

    selling_hints = [kw.term for kw in hot_keywords if kw.term in DOMAIN_PHRASES][:5]
    return CompetitorSignals(
        evidence_run_id=evidence_run_id,
        evidence_source_name=evidence_source_name,
        sample_count=len(rows),
        price_band_summary=price_band_summary,
        price_positioning=price_positioning,
        hot_keywords=hot_keywords,
        top_competitors=top_competitors,
        competitor_titles=competitor_titles,
        selling_point_hints=selling_hints,
    )


def summarize_trial_feedback(db_path: Path, model_id: int) -> LearningSummaryOutV1:
    with get_connection(db_path) as conn:
        pubs = conn.execute(
            """
            SELECT id, draft_title_snapshot, draft_version_snapshot
            FROM published_listings
            WHERE model_id = ?
            ORDER BY published_at DESC, id DESC
            """,
            (model_id,),
        ).fetchall()

    if not pubs:
        return LearningSummaryOutV1(
            total_publications=0,
            observed_publications=0,
            winning_patterns=[],
            underperforming_patterns=[],
            status_note="该模型尚无已上架测款记录。发布草稿并用 Edge 插件同步每日浏览/想要/有效咨询后，Agent 将自动根据真实转化表现持续进化。",
        )

    from app.services.test_metrics_service import compare_publications

    pub_map = {str(p["id"]): p for p in pubs}
    comparisons = compare_publications(db_path, list(pub_map.keys()))

    observed: list[TrialPatternOutV1] = []
    for comp in comparisons:
        pub = pub_map[comp.publication_id]
        has_signal = (
            comp.qualified_inquiries is not None
            or comp.latest_wants is not None
            or comp.latest_views is not None
        )
        if not has_signal:
            continue
        observed.append(
            TrialPatternOutV1(
                publication_id=comp.publication_id,
                draft_title=str(pub["draft_title_snapshot"]),
                version_label=str(pub["draft_version_snapshot"]),
                days_elapsed=comp.days_elapsed,
                qualified_inquiries=comp.qualified_inquiries,
                latest_wants=comp.latest_wants,
                latest_views=comp.latest_views,
            )
        )

    winners = [
        p for p in observed
        if (p.qualified_inquiries or 0) > 0 or (p.latest_wants or 0) >= 5
    ]
    winners.sort(
        key=lambda p: (
            -(p.qualified_inquiries or 0),
            -(p.latest_wants or 0),
            -(p.latest_views or 0),
        )
    )

    weak = [
        p for p in observed
        if p not in winners and (
            (p.days_elapsed >= 3 and (p.qualified_inquiries == 0 or (p.latest_wants or 0) <= 1))
            or ((p.latest_views or 0) >= 50 and (p.qualified_inquiries or 0) == 0 and (p.latest_wants or 0) == 0)
        )
    ]

    if winners:
        top = winners[0]
        inq_text = f"{top.qualified_inquiries} 条有效咨询" if top.qualified_inquiries is not None else "待补咨询数"
        wants_text = f"{top.latest_wants} 想要" if top.latest_wants is not None else ""
        status_note = (
            f"已追踪 {len(observed)}/{len(pubs)} 条上架记录，表现最佳为「{top.draft_title}」"
            f"（{inq_text}{(' / ' + wants_text) if wants_text else ''}），已自动作为 Agent 写作正向参考。"
        )
    else:
        status_note = f"已有 {len(pubs)} 条上架记录（{len(observed)} 条有指标），继续补充每日有效咨询后可提炼高转化标题规律。"

    return LearningSummaryOutV1(
        total_publications=len(pubs),
        observed_publications=len(observed),
        winning_patterns=winners[:3],
        underperforming_patterns=weak[:3],
        status_note=status_note,
    )


def _playbook_row_out(row: sqlite3.Row) -> PlaybookRuleOutV1:
    return PlaybookRuleOutV1(
        id=str(row["id"]),
        model_id=str(row["model_id"]) if row["model_id"] is not None else None,
        rule_type=row["rule_type"],
        content=row["content"],
        source=row["source"],
        confidence_score=float(row["confidence_score"]),
        evidence_summary=row["evidence_summary"] or "",
        created_at=response_timestamp(row["created_at"]),
    )


def list_playbook_rules(db_path: Path, model_id: int) -> list[PlaybookRuleOutV1]:
    with get_connection(db_path) as conn:
        _require_model_row(conn, model_id)
        rows = conn.execute(
            """
            SELECT * FROM agent_playbooks
            WHERE model_id = ? OR model_id IS NULL
            ORDER BY CASE WHEN model_id IS NOT NULL THEN 0 ELSE 1 END, confidence_score DESC, id DESC
            """,
            (model_id,),
        ).fetchall()
    return [_playbook_row_out(r) for r in rows]


def add_playbook_rule(
    db_path: Path,
    model_id: int,
    payload: PlaybookRuleCreateV1,
    *,
    source: str = "manual",
    confidence_score: float = 1.0,
) -> PlaybookRuleOutV1:
    now = utc_now_iso()
    target_model_id = None if payload.global_scope else model_id
    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        _require_model_row(conn, model_id)
        cur = conn.execute(
            """
            INSERT INTO agent_playbooks (
                model_id, rule_type, content, source, confidence_score, evidence_summary, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                target_model_id,
                payload.rule_type,
                payload.content.strip(),
                source,
                confidence_score,
                payload.evidence_summary.strip(),
                now,
            ),
        )
        row = conn.execute("SELECT * FROM agent_playbooks WHERE id = ?", (cur.lastrowid,)).fetchone()
    assert row is not None
    return _playbook_row_out(row)


def delete_playbook_rule(db_path: Path, model_id: int, rule_id: int) -> bool:
    with get_connection(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        _require_model_row(conn, model_id)
        cur = conn.execute(
            "DELETE FROM agent_playbooks WHERE id = ? AND (model_id = ? OR model_id IS NULL)",
            (rule_id, model_id),
        )
        return cur.rowcount > 0


def _call_strategy_llm(db_path: Path, system_prompt: str, user_payload: dict) -> tuple[dict, str] | None:
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT base_url, api_key, model_name, temperature FROM ai_settings WHERE id = 1").fetchone()
    if row is None or not str(row["api_key"] or "").strip():
        return None

    client_kwargs: dict[str, str] = {"api_key": str(row["api_key"]).strip()}
    if str(row["base_url"] or "").strip():
        client_kwargs["base_url"] = str(row["base_url"]).strip()
    model_name = str(row["model_name"] or "deepseek-chat").strip() or "deepseek-chat"
    client = OpenAI(**client_kwargs)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
    ]
    try:
        try:
            resp = client.chat.completions.create(
                model=model_name,
                temperature=0.5,
                response_format={"type": "json_object"},
                messages=messages,
            )
        except Exception:
            resp = client.chat.completions.create(
                model=model_name,
                temperature=0.5,
                messages=messages,
            )
        raw = (resp.choices[0].message.content or "").strip()
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.DOTALL)
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed, f"openai:{model_name}"
    except Exception:
        return None
    return None


def _heuristic_traffic_directions(
    *,
    model_name: str,
    aliases: list[str],
    category: str,
    offer: ModelOfferV1 | None,
    signals: CompetitorSignals,
    learning: LearningSummaryOutV1,
) -> list[TrafficDirectionOutV1]:
    primary_alias = next((a for a in aliases if a.strip() and a.strip() != model_name), model_name)
    hot_terms = [kw.term for kw in signals.hot_keywords if kw.term != model_name]
    top_kw = hot_terms[:4] or (
        ["AI视频生成", "短视频", "漫剧分镜"] if category == "video_generation" else ["API接口", "开发者", "稳定接入"]
    )
    cap_hint = offer.capabilities[0] if (offer and offer.capabilities) else "核心能力体验"
    delivery_hint = offer.delivery_method if (offer and offer.delivery_method) else "规范交付"
    limit_hint = offer.usage_limits if (offer and offer.usage_limits) else "清晰配额"
    top_peer = signals.top_competitors[0] if signals.top_competitors else None

    directions: list[TrafficDirectionOutV1] = [
        TrafficDirectionOutV1(
            name="精准型号搜词拦截（吃搜索主流量）",
            angle=f"{primary_alias}精准搜索词与{cap_hint}实测交付",
            target_buyer=f"已在小红书/B站种草、直接来闲鱼搜「{primary_alias}」的高意向买家",
            recommended_keywords=[primary_alias, *top_kw[:3]],
            title_example=f"{primary_alias} {top_kw[0] if top_kw else model_name} {cap_hint} {delivery_hint}"[:30],
            rationale=(
                f"同行头部爆款标题均把核心型号词前置（如「{top_peer.title[:22]}…」"
                f"{f'，{top_peer.want_count}人想要' if top_peer and top_peer.want_count else ''}）。"
                "闲鱼搜索权重集中在前 12 字，先抢精确型号+高频别名词。"
                if top_peer
                else "闲鱼精准搜索成交率最高，标题前 12 字放入模型名+高频别名+核心场景词可稳定承接刚需搜索。"
            ),
            cta_tip="正文结尾加「点右下角【我想要】发你需要的使用场景，拍前先确认细节」，撬动闲鱼互动推荐权重。",
        ),
        TrafficDirectionOutV1(
            name="场景痛点差异化（避开纯低价内卷）",
            angle=(
                f"短视频分镜创作与{limit_hint}稳定体验"
                if category == "video_generation"
                else f"高效开发接入与{limit_hint}稳定使用"
            ),
            target_buyer=(
                "短视频剪辑、漫剧分镜、电商素材创作者（在意出片稳定与效率，不盲目贪低价）"
                if category == "video_generation"
                else "个人开发者、小团队与高频效率用户（在意稳定与清晰售后）"
            ),
            recommended_keywords=(
                [primary_alias, "短视频", "分镜", limit_hint]
                if category == "video_generation"
                else [primary_alias, "稳定接入", limit_hint, delivery_hint]
            ),
            title_example=(
                f"{primary_alias} 短视频分镜 {limit_hint} {delivery_hint}"[:30]
                if category == "video_generation"
                else f"{primary_alias} 开发者接入 {limit_hint} {delivery_hint}"[:30]
            ),
            rationale=signals.price_positioning,
            cta_tip="首图用大字标出「场景 + 交付方式 + 售后承诺」，过滤纯白嫖低价党，提高有效咨询占比。",
        ),
        TrafficDirectionOutV1(
            name="省心交付与售后信任（提咨询转化率）",
            angle=f"新手友好{delivery_hint}与清晰售后保障",
            target_buyer="怕踩坑、怕跑路、希望上手直接能用的闲鱼新手买家",
            recommended_keywords=[primary_alias, delivery_hint, cap_hint, "新手上手"],
            title_example=f"{primary_alias} {delivery_hint} {cap_hint} 新手指南"[:30],
            rationale=(
                f"结合你历史表现最佳链接「{learning.winning_patterns[0].draft_title}」的转化表现，持续强化真实交付与售后确定性可提升私聊咨询。"
                if learning.winning_patterns
                else "同行大量低价帖带有“售出不退”免责声明，我方明确交付方式与售后约定能形成明显信任反差。"
            ),
            cta_tip="正文用 1-2-3 编号写清拍下到交付的 3 步流程，降低买家决策门槛。",
        ),
    ]
    return directions


def recommend_draft_strategy(
    db_path: Path,
    model_id: int,
    *,
    evidence_run_id: str | None = None,
    use_ai: bool = True,
) -> StrategyRecommendationOutV1:
    with get_connection(db_path) as conn:
        model = _require_model_row(conn, model_id)
        offer = _current_offer_obj(conn, model_id)
        resolved_run_id, source_name, rows = _resolve_market_evidence(conn, model_id, evidence_run_id)
        aliases = json_loads_list(model["aliases_json"])
        model_name = str(model["name"])
        category = str(model["category"])

    signals = mine_competitor_signals(
        rows,
        model_name=model_name,
        model_aliases=aliases,
        offer=offer,
        evidence_run_id=resolved_run_id,
        evidence_source_name=source_name,
    )
    learning = summarize_trial_feedback(db_path, model_id)
    playbook_rules = list_playbook_rules(db_path, model_id)

    directions: list[TrafficDirectionOutV1] | None = None
    generator_source = "heuristic_advisor"

    if use_ai:
        system_prompt = (
            "你是资深闲鱼虚拟/AI技术服务流量增长顾问与选品操盘手。"
            "基于我方已确认交付方案、采集到的同行热词/爆款样本、我方历史7天测款反馈和已沉淀的Playbook规则，"
            "为运营者推荐 3~4 个高转化、合规的「闲鱼写稿与流量方向」。"
            "硬性约束：严禁建议翻墙、梯子、免翻、代充官方账号、破解、微信引流、白嫖、无限额度等违规或未确认承诺；"
            "title_example 必须 <=30 字且切中闲鱼搜索关键词。"
            "仅返回 JSON 对象，结构：{\"traffic_directions\": [{\"name\": str, \"angle\": str, "
            "\"target_buyer\": str, \"recommended_keywords\": [str], \"title_example\": str, "
            "\"rationale\": str, \"cta_tip\": str}]}。"
        )
        llm_input = {
            "model_name": model_name,
            "aliases": aliases,
            "category": category,
            "confirmed_offer": offer.model_dump() if offer else None,
            "price_positioning": signals.price_positioning,
            "hot_keywords": [k.model_dump() for k in signals.hot_keywords[:10]],
            "top_competitors": [c.model_dump() for c in signals.top_competitors[:5]],
            "trial_learning": learning.model_dump(),
            "playbook_rules": [r.content for r in playbook_rules[:10]],
        }
        ai_res = _call_strategy_llm(db_path, system_prompt, llm_input)
        if ai_res is not None:
            parsed, src = ai_res
            raw_dirs = parsed.get("traffic_directions")
            if isinstance(raw_dirs, list) and raw_dirs:
                built: list[TrafficDirectionOutV1] = []
                for item in raw_dirs[:4]:
                    if not isinstance(item, dict):
                        continue
                    name = str(item.get("name") or "").strip()
                    angle = str(item.get("angle") or "").strip()
                    if not name or not angle:
                        continue
                    kws = item.get("recommended_keywords")
                    clean_kws = [
                        str(k).strip() for k in (kws if isinstance(kws, list) else [])
                        if str(k).strip() and not _is_blacklisted(str(k).strip())
                    ][:6]
                    built.append(
                        TrafficDirectionOutV1(
                            name=name[:60],
                            angle=angle[:120],
                            target_buyer=str(item.get("target_buyer") or "闲鱼精准搜索买家").strip()[:160],
                            recommended_keywords=clean_kws or [model_name],
                            title_example=str(item.get("title_example") or f"{model_name} {angle}").strip()[:30],
                            rationale=str(item.get("rationale") or "结合同行高热样本与我方交付优势推荐").strip()[:300],
                            cta_tip=str(item.get("cta_tip") or "结尾引导点想要并私聊确认使用场景").strip()[:200],
                        )
                    )
                if built:
                    directions = built
                    generator_source = src

    if not directions:
        directions = _heuristic_traffic_directions(
            model_name=model_name,
            aliases=aliases,
            category=category,
            offer=offer,
            signals=signals,
            learning=learning,
        )

    return StrategyRecommendationOutV1(
        model_id=str(model_id),
        model_name=model_name,
        evidence_run_id=signals.evidence_run_id,
        evidence_source_name=signals.evidence_source_name,
        sample_count=signals.sample_count,
        price_positioning=signals.price_positioning,
        hot_keywords=signals.hot_keywords,
        top_competitors=signals.top_competitors,
        traffic_directions=directions,
        learning_summary=learning,
        playbook_rules=playbook_rules,
        generator_source=generator_source,
    )


def evolve_playbook(
    db_path: Path,
    model_id: int,
    *,
    evidence_run_id: str | None = None,
    use_ai: bool = True,
) -> PlaybookEvolveOutV1:
    with get_connection(db_path) as conn:
        model = _require_model_row(conn, model_id)
        offer = _current_offer_obj(conn, model_id)
        resolved_run_id, source_name, rows = _resolve_market_evidence(conn, model_id, evidence_run_id)
        aliases = json_loads_list(model["aliases_json"])
        model_name = str(model["name"])

    signals = mine_competitor_signals(
        rows,
        model_name=model_name,
        model_aliases=aliases,
        offer=offer,
        evidence_run_id=resolved_run_id,
        evidence_source_name=source_name,
    )
    learning = summarize_trial_feedback(db_path, model_id)
    existing = list_playbook_rules(db_path, model_id)
    existing_norm = {normalize_term(r.content) for r in existing}

    candidates: list[tuple[str, str, str, float, str]] = []
    generator_source = "heuristic_evolver"

    if use_ai and (signals.sample_count > 0 or learning.observed_publications > 0):
        system_prompt = (
            "你是闲鱼AI商品运营复盘专家。根据最新同行数据和我方7天真实测款数据，提炼 2~3 条简短、可复用、"
            "不与已有规则重复的写作进化规则，让后续写稿 Agent 越来越精准。"
            "严禁包含违规词或编造未确认承诺。"
            "仅返回 JSON 对象：{\"rules\": [{\"rule_type\": \"keyword\"|\"title_formula\"|\"traffic_angle\"|\"avoid\"|\"winning_pattern\", "
            "\"content\": str, \"evidence_summary\": str}]}。"
        )
        ai_res = _call_strategy_llm(
            db_path,
            system_prompt,
            {
                "model_name": model_name,
                "hot_keywords": [k.model_dump() for k in signals.hot_keywords[:8]],
                "top_competitors": [c.model_dump() for c in signals.top_competitors[:4]],
                "learning": learning.model_dump(),
                "existing_rules": [r.content for r in existing[:12]],
            },
        )
        if ai_res is not None:
            parsed, src = ai_res
            raw_rules = parsed.get("rules")
            if isinstance(raw_rules, list):
                valid_types = {"keyword", "title_formula", "traffic_angle", "avoid", "winning_pattern"}
                for item in raw_rules[:3]:
                    if not isinstance(item, dict):
                        continue
                    rtype = str(item.get("rule_type") or "traffic_angle")
                    if rtype not in valid_types:
                        rtype = "traffic_angle"
                    content = str(item.get("content") or "").strip()
                    if len(content) >= 6:
                        candidates.append((
                            rtype,
                            content[:300],
                            "ai_evolved",
                            0.9,
                            str(item.get("evidence_summary") or "AI 综合同行与测款提炼")[:200],
                        ))
                if candidates:
                    generator_source = src

    if not candidates:
        if learning.winning_patterns:
            top = learning.winning_patterns[0]
            inq_part = f"7天有效咨询 {top.qualified_inquiries} 条" if top.qualified_inquiries is not None else ""
            wants_part = f"想要 {top.latest_wants}" if top.latest_wants is not None else ""
            metric_desc = " / ".join(p for p in (inq_part, wants_part) if p)
            candidates.append((
                "winning_pattern",
                f"复用已验证高转化标题结构「{top.draft_title}」（{metric_desc}），继续前置核心型号词并保留场景化钩子。",
                "trial_feedback",
                1.0,
                f"来自上架记录 #{top.publication_id} 实测数据",
            ))
        if learning.underperforming_patterns:
            weak = learning.underperforming_patterns[0]
            candidates.append((
                "avoid",
                f"避免沿用低转化标题方向「{weak.draft_title}」（已测 {weak.days_elapsed} 天转化偏弱），改为更具体的买家痛点词。",
                "trial_feedback",
                0.85,
                f"来自上架记录 #{weak.publication_id} 实测复盘",
            ))
        if signals.hot_keywords:
            top_terms = "、".join(k.term for k in signals.hot_keywords[:5])
            candidates.append((
                "keyword",
                f"优先切入同行高频流量词：{top_terms}（结合我方已确认方案自然融入标题前 15 字与首段）。",
                "ai_evolved",
                0.8,
                f"来自市场证据批次 #{signals.evidence_run_id}（{signals.sample_count} 条样本）",
            ))

    added: list[PlaybookRuleOutV1] = []
    for rtype, content, src, conf, ev_summary in candidates:
        norm = normalize_term(content)
        if not norm or norm in existing_norm:
            continue
        existing_norm.add(norm)
        created = add_playbook_rule(
            db_path,
            model_id,
            PlaybookRuleCreateV1(
                rule_type=rtype,
                content=content,
                global_scope=False,
                evidence_summary=ev_summary,
            ),
            source=src,
            confidence_score=conf,
        )
        added.append(created)

    return PlaybookEvolveOutV1(
        added_rules=added,
        rules=list_playbook_rules(db_path, model_id),
        evidence_run_id=signals.evidence_run_id,
        generator_source=generator_source,
    )


def build_xianyu_agent_context(
    db_path: Path,
    model_id: int,
    *,
    model_name: str,
    model_aliases: list[str],
    offer: ModelOfferV1,
    evidence_rows: list[sqlite3.Row],
) -> dict:
    """Assemble peer signals, winning trial history, and playbook rules for the Draft Agent."""
    signals = mine_competitor_signals(
        evidence_rows,
        model_name=model_name,
        model_aliases=model_aliases,
        offer=offer,
    )
    learning = summarize_trial_feedback(db_path, model_id)
    playbook = list_playbook_rules(db_path, model_id)

    trial_winners = [
        f"标题「{p.draft_title}」（有效咨询 {p.qualified_inquiries if p.qualified_inquiries is not None else '未记'}，"
        f"想要 {p.latest_wants if p.latest_wants is not None else '未记'}，浏览 {p.latest_views if p.latest_views is not None else '未记'}）"
        for p in learning.winning_patterns
    ]
    trial_weak = [
        f"标题「{p.draft_title}」（已上架 {p.days_elapsed} 天，转化偏低）"
        for p in learning.underperforming_patterns
    ]
    return {
        "top_keywords": [k.term for k in signals.hot_keywords[:8]],
        "selling_points": signals.selling_point_hints,
        "price_band_summary": signals.price_band_summary,
        "competitor_titles": signals.competitor_titles[:5],
        "playbook_rules": [f"[{r.rule_type}] {r.content}" for r in playbook[:10]],
        "trial_winners": trial_winners,
        "trial_weak": trial_weak,
    }
