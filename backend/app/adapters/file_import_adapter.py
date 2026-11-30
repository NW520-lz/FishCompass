"""CSV and JSON file import adapter with strict null-vs-zero semantics."""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from typing import Any

from app.adapters.collector_base import NormalizedSample


MISSING_TOKENS = {"", "null", "none", "nil", "na", "n/a", "-", "—", "未知"}

FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "item_id": ("item_id", "id", "商品id", "商品ID"),
    "title": ("title", "商品标题", "标题"),
    "url": ("url", "detail_url", "link", "商品链接", "链接", "原链接"),
    "seller_id": ("seller_id", "seller", "卖家标识", "卖家id", "卖家ID"),
    "seller_name": ("seller_name", "卖家名称", "卖家昵称", "卖家"),
    "price": ("price", "标价", "价格", "商品价格"),
    "want_count": ("want_count", "want_cnt", "want_num", "wants", "想要人数", "想要数"),
    "view_count": ("view_count", "view_cnt", "views", "浏览量"),
    "source": ("source", "数据来源", "来源"),
    "observed_at": ("observed_at", "观察时间", "采集时间", "created_at"),
    "matched_keywords": ("matched_keywords", "keywords", "search_keyword", "keyword", "搜索词", "关键词"),
    "is_demo": ("is_demo", "演示数据"),
}


def _pick_raw(row: dict[str, Any], canonical: str) -> Any:
    lowered = {str(k).strip().lower(): v for k, v in row.items()}
    for alias in FIELD_ALIASES[canonical]:
        if alias in row:
            return row[alias]
        alias_low = alias.lower()
        if alias_low in lowered:
            return lowered[alias_low]
    return None


def _is_missing(value: Any) -> bool:
    if value is None or isinstance(value, bool):
        return True
    if isinstance(value, str):
        return value.strip().lower() in MISSING_TOKENS
    return False


def parse_optional_str(value: Any) -> str | None:
    if _is_missing(value):
        return None
    cleaned = str(value).strip()
    return cleaned if cleaned else None


def parse_optional_int(value: Any) -> int | None:
    if _is_missing(value):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    text = str(value).strip().replace(",", "")
    if text.lower() in MISSING_TOKENS:
        return None
    try:
        return int(float(text))
    except ValueError as exc:
        raise ValueError(f"无法解析整数字段: {value!r}") from exc


def parse_optional_float(value: Any) -> float | None:
    if _is_missing(value):
        return None
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    text = str(value).strip().replace(",", "").lstrip("¥￥$")
    if text.lower() in MISSING_TOKENS:
        return None
    try:
        return round(float(text), 2)
    except ValueError as exc:
        raise ValueError(f"无法解析价格字段: {value!r}") from exc


def parse_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "是"}:
        return True
    if text in {"0", "false", "no", "n", "否", ""}:
        return False
    return default


def parse_keywords(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        items = [str(v).strip() for v in value if str(v).strip()]
    else:
        raw = str(value).strip()
        if not raw or raw.lower() in MISSING_TOKENS:
            return []
        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    items = [str(v).strip() for v in parsed if str(v).strip()]
                else:
                    items = [raw]
            except json.JSONDecodeError:
                items = [part.strip() for part in raw.replace("|", ",").replace(";", ",").split(",") if part.strip()]
        else:
            items = [part.strip() for part in raw.replace("|", ",").replace(";", ",").split(",") if part.strip()]
    seen: set[str] = set()
    deduped: list[str] = []
    for item in items:
        low = item.lower()
        if low not in seen:
            seen.add(low)
            deduped.append(item)
    return deduped


def normalize_raw_record(
    raw: dict[str, Any],
    *,
    default_source: str,
    default_is_demo: bool,
    fallback_observed_at: str | None = None,
) -> NormalizedSample:
    """Convert one raw CSV/JSON object into a NormalizedSample."""
    item_id = parse_optional_str(_pick_raw(raw, "item_id"))
    title = parse_optional_str(_pick_raw(raw, "title"))
    url = parse_optional_str(_pick_raw(raw, "url"))
    if not item_id or not title or not url:
        raise ValueError("每条样本必须包含 item_id（商品ID）、title（标题）和 url（链接）")

    observed_at = parse_optional_str(_pick_raw(raw, "observed_at"))
    if not observed_at:
        observed_at = fallback_observed_at or datetime.now(timezone.utc).isoformat()

    source = parse_optional_str(_pick_raw(raw, "source")) or default_source
    is_demo_raw = _pick_raw(raw, "is_demo")
    is_demo = parse_bool(is_demo_raw, default=default_is_demo)

    return NormalizedSample(
        item_id=item_id,
        title=title,
        url=url,
        seller_id=parse_optional_str(_pick_raw(raw, "seller_id")),
        seller_name=parse_optional_str(_pick_raw(raw, "seller_name")),
        price=parse_optional_float(_pick_raw(raw, "price")),
        want_count=parse_optional_int(_pick_raw(raw, "want_count")),
        view_count=parse_optional_int(_pick_raw(raw, "view_count")),
        source=source,
        observed_at=observed_at,
        matched_keywords=parse_keywords(_pick_raw(raw, "matched_keywords")),
        is_demo=is_demo,
    )


def parse_csv_bytes(
    content: bytes,
    *,
    default_source: str = "csv_import",
    default_is_demo: bool = False,
) -> list[NormalizedSample]:
    """Parse UTF-8 (with optional BOM) CSV bytes into NormalizedSample items."""
    text = content.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("CSV 文件为空或缺少表头")
    fallback_ts = datetime.now(timezone.utc).isoformat()
    samples: list[NormalizedSample] = []
    for row in reader:
        if not any(str(v or "").strip() for v in row.values()):
            continue
        samples.append(
            normalize_raw_record(
                row,
                default_source=default_source,
                default_is_demo=default_is_demo,
                fallback_observed_at=fallback_ts,
            )
        )
    if not samples:
        raise ValueError("CSV 文件中没有有效样本行")
    return samples


def parse_json_records(
    records: list[dict[str, Any]],
    *,
    default_source: str = "json_import",
    default_is_demo: bool = False,
) -> list[NormalizedSample]:
    """Normalize a list of JSON record dicts into NormalizedSample items."""
    if not records:
        raise ValueError("JSON 样本列表为空")
    fallback_ts = datetime.now(timezone.utc).isoformat()
    return [
        normalize_raw_record(
            rec,
            default_source=default_source,
            default_is_demo=default_is_demo,
            fallback_observed_at=fallback_ts,
        )
        for rec in records
    ]


def parse_json_bytes(
    content: bytes,
    *,
    default_source: str = "json_import",
    default_is_demo: bool = False,
) -> list[NormalizedSample]:
    """Parse UTF-8 JSON bytes (array or {items: [...]}) into NormalizedSample items."""
    payload = json.loads(content.decode("utf-8-sig"))
    if isinstance(payload, dict) and isinstance(payload.get("items"), list):
        records = payload["items"]
        default_source = str(payload.get("source") or default_source)
        default_is_demo = bool(payload.get("is_demo", default_is_demo))
    elif isinstance(payload, list):
        records = payload
    else:
        raise ValueError("JSON 必须是商品数组，或包含 items 数组的对象")
    return parse_json_records(
        records,
        default_source=default_source,
        default_is_demo=default_is_demo,
    )
