"""Opportunity board ranking, observation-zone diagnostics, and competitor insight extraction."""

from __future__ import annotations

import re
import statistics
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from app.schemas import (
    CollectionStatusOut,
    CompetitorInsightsOut,
    ModelOut,
    OpportunityBoardOut,
    OpportunityEntryOut,
    ProductObservationOut,
)
from app.services.ingestion_service import get_latest_run, get_latest_success_run, get_run_by_id
from app.services.matching_service import get_run_observations, list_models, match_observations_to_model

MIN_VALID_SAMPLES = 3
MIN_TOTAL_WANTS = 5

SELLING_POINT_SIGNALS: tuple[tuple[str, str], ...] = (
    ("直连", "官方直连 / 稳定不掉线"),
    ("官转", "官转官方通道背书"),
    ("高并发", "高并发 / 稳定不限速"),
    ("开发者", "开发者额度 / 批量低价"),
    ("按量", "按量计费 / 灵活充值"),
    ("包月", "包月套餐 / 固定预算"),
    ("不限", "高配额 / 少限制卖点"),
    ("源码", "附带配置或部署教程"),
    ("独享", "独享账号或独立 Key"),
    ("api", "标准 API 接口即插即用"),
    ("key", "支持 Key 直接接入客户端"),
    ("4k", "高画质 / 高分辨率生成"),
    ("无水印", "纯净导出无水印"),
    ("秒出", "低延迟 / 快速出片"),
)


def extract_competitor_insights(samples: list[ProductObservationOut]) -> CompetitorInsightsOut:
    """Derive top competitor keywords, selling points, price bands, and cover notes."""
    token_counts: Counter[str] = Counter()
    selling_counts: Counter[str] = Counter()

    for sample in samples:
        for kw in sample.matched_keywords:
            cleaned = kw.strip()
            if cleaned:
                token_counts[cleaned] += 2

        # Extract meaningful Chinese / alphanumeric terms from titles
        for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9.+-]{1,24}|[\u4e00-\u9fff]{2,8}", sample.title):
            low = token.lower()
            if low in {"闲鱼", "全新", "支持", "提供", "代发", "链接", "拍前", "咨询"}:
                continue
            token_counts[token] += 1

        title_low = sample.title.lower()
        for needle, label in SELLING_POINT_SIGNALS:
            if needle in title_low:
                selling_counts[label] += 1

    top_keywords = [term for term, _ in token_counts.most_common(8)]
    selling_points = [label for label, _ in selling_counts.most_common(5)]

    buckets = [
        {"band": "≤ ¥10（引流/小额试用）", "count": 0},
        {"band": "¥10 - ¥50（主力走量）", "count": 0},
        {"band": "¥50 - ¥200（高客单套餐）", "count": 0},
        {"band": "> ¥200（企业/定制交付）", "count": 0},
    ]
    for sample in samples:
        if sample.price is None:
            continue
        if sample.price <= 10:
            buckets[0]["count"] = int(buckets[0]["count"]) + 1
        elif sample.price <= 50:
            buckets[1]["count"] = int(buckets[1]["count"]) + 1
        elif sample.price <= 200:
            buckets[2]["count"] = int(buckets[2]["count"]) + 1
        else:
            buckets[3]["count"] = int(buckets[3]["count"]) + 1

    cover_suggestions = [
        "顶部大字写清核心模型名与客户端/接口兼容性，首图勿出现平台禁用词汇",
        "中部用单列列出「计费单位 + 起步价」或「交付形态」，与引流低价区做区分",
    ]
    if selling_points:
        cover_suggestions.append(f"高频同行诉求参考：{selling_points[0]}")

    return CompetitorInsightsOut(
        top_keywords=top_keywords,
        selling_points=selling_points,
        price_bands=buckets,
        cover_suggestions=cover_suggestions,
    )


def _evaluate_model_entry(
    model: ModelOut,
    matched_samples: list[ProductObservationOut],
) -> OpportunityEntryOut:
    total_matched = len(matched_samples)
    valid_samples = [
        s for s in matched_samples if s.seller_id is not None and s.want_count is not None
    ]
    missing_seller_count = sum(1 for s in matched_samples if s.seller_id is None)
    missing_want_count = sum(1 for s in matched_samples if s.want_count is None)
    missing_price_count = sum(1 for s in matched_samples if s.price is None)

    valid_count = len(valid_samples)
    if valid_count > 0:
        unique_seller_count = len({s.seller_id for s in valid_samples if s.seller_id})
        total_want_count: int | None = sum(s.want_count or 0 for s in valid_samples)
        avg_want_count: float | None = round(total_want_count / valid_count, 2)
    else:
        unique_seller_count = len({s.seller_id for s in matched_samples if s.seller_id})
        known_wants = [s.want_count for s in matched_samples if s.want_count is not None]
        total_want_count = sum(known_wants) if known_wants else None
        avg_want_count = (
            round(total_want_count / len(known_wants), 2)
            if total_want_count is not None and known_wants
            else None
        )

    prices = [s.price for s in matched_samples if s.price is not None]
    price_min = min(prices) if prices else None
    price_max = max(prices) if prices else None
    price_median = round(float(statistics.median(prices)), 2) if prices else None

    reasons: list[str] = []
    if total_matched == 0:
        reasons.append("暂无匹配样本")
    else:
        if valid_count < MIN_VALID_SAMPLES:
            reasons.append(f"有效样本不足（{valid_count}/{MIN_VALID_SAMPLES}，需同时具备卖家标识和想要人数）")
        if (total_want_count or 0) < MIN_TOTAL_WANTS:
            reasons.append(f"有效样本想要人数合计不足（{total_want_count or 0}/{MIN_TOTAL_WANTS}）")
        if missing_seller_count > 0 or missing_want_count > 0:
            reasons.append(
                f"样本存在缺失字段（缺卖家 {missing_seller_count} 条，缺想要数 {missing_want_count} 条）"
            )

    qualified = valid_count >= MIN_VALID_SAMPLES and (total_want_count or 0) >= MIN_TOTAL_WANTS
    insights = extract_competitor_insights(matched_samples)

    sorted_preview = sorted(
        matched_samples,
        key=lambda s: (s.want_count is None, -(s.want_count or 0), s.item_id),
    )[:5]

    return OpportunityEntryOut(
        rank=None,
        model_id=model.id,
        model_name=model.name,
        category=model.category,
        is_integrated=model.is_integrated,
        readiness_ready=model.readiness.ready,
        qualified=qualified,
        reasons=reasons if not qualified else [],
        is_sample_stats=True,
        unique_seller_count=unique_seller_count,
        valid_sample_count=valid_count,
        total_matched_count=total_matched,
        total_want_count=total_want_count,
        avg_want_count=avg_want_count,
        price_min=price_min,
        price_max=price_max,
        price_median=price_median,
        missing_seller_count=missing_seller_count,
        missing_want_count=missing_want_count,
        missing_price_count=missing_price_count,
        has_demo_data=any(s.is_demo for s in matched_samples),
        top_keywords=insights.top_keywords[:5],
        sample_preview=sorted_preview,
    )


def build_collection_status(
    db_path: Path,
    *,
    stale_hours: int = 26,
    next_scheduled_at: str | None = None,
    now_utc: datetime | None = None,
) -> CollectionStatusOut:
    last_success = get_latest_success_run(db_path)
    latest = get_latest_run(db_path)
    now = now_utc or datetime.now(timezone.utc)

    latest_failed = latest is not None and latest.status == "failed"
    is_stale = False
    stale_reason: str | None = None

    if last_success is None:
        is_stale = True
        stale_reason = "尚无成功采集或导入记录"
    else:
        finished_dt = datetime.fromisoformat(last_success.finished_at)
        if finished_dt.tzinfo is None:
            finished_dt = finished_dt.replace(tzinfo=timezone.utc)
        age_hours = (now - finished_dt).total_seconds() / 3600.0
        if age_hours > stale_hours:
            is_stale = True
            stale_reason = f"最近成功样本距今已超过 {int(age_hours)} 小时（阈值 {stale_hours} 小时）"

    return CollectionStatusOut(
        last_success_run=last_success,
        latest_run=latest,
        latest_failed=latest_failed,
        latest_failure_message=latest.error_message if latest_failed and latest else None,
        latest_failure_at=latest.finished_at if latest_failed and latest else None,
        is_stale=is_stale,
        stale_reason=stale_reason,
        next_scheduled_at=next_scheduled_at,
    )


def compute_opportunity_board(
    db_path: Path,
    *,
    run_id: int | None = None,
    category: str = "",
    integrated: str = "",
    q: str = "",
    stale_hours: int = 26,
    next_scheduled_at: str | None = None,
) -> OpportunityBoardOut:
    """Build formal ranked board and observation zone from the latest (or chosen) successful run."""
    target_run = get_run_by_id(db_path, run_id) if run_id is not None else get_latest_success_run(db_path)
    if target_run is not None and target_run.status != "success":
        target_run = get_latest_success_run(db_path)

    status = build_collection_status(
        db_path,
        stale_hours=stale_hours,
        next_scheduled_at=next_scheduled_at,
    )

    models = list_models(db_path)
    observations = get_run_observations(db_path, target_run.id) if target_run is not None else []

    cat_filter = category.strip().lower()
    int_filter = integrated.strip().lower()
    q_low = q.strip().lower()

    ranked: list[OpportunityEntryOut] = []
    observation_zone: list[OpportunityEntryOut] = []

    for model in models:
        if cat_filter and model.category.lower() != cat_filter:
            continue
        if int_filter == "true" and not model.is_integrated:
            continue
        if int_filter == "false" and model.is_integrated:
            continue
        if q_low:
            haystack = " ".join([model.name, *model.aliases, *model.keywords]).lower()
            if q_low not in haystack:
                continue

        matched = match_observations_to_model(observations, model)
        entry = _evaluate_model_entry(model, matched)
        if entry.qualified:
            ranked.append(entry)
        else:
            observation_zone.append(entry)

    # Sort qualified models strictly by fewer sellers first, then higher avg want count.
    ranked.sort(
        key=lambda e: (
            e.unique_seller_count,
            -(e.avg_want_count or 0.0),
            -(e.total_want_count or 0),
            e.model_name.lower(),
        )
    )
    for idx, entry in enumerate(ranked, start=1):
        entry.rank = idx

    observation_zone.sort(
        key=lambda e: (
            -(e.valid_sample_count),
            -(e.total_want_count or 0),
            e.model_name.lower(),
        )
    )

    return OpportunityBoardOut(
        run=target_run,
        status=status,
        thresholds={
            "min_valid_samples": MIN_VALID_SAMPLES,
            "min_total_wants": MIN_TOTAL_WANTS,
        },
        ranked=ranked,
        observation_zone=observation_zone,
    )
