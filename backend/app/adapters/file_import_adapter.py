"""CSV and JSON file import adapter with strict null-vs-zero semantics."""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.adapters.collector_base import NormalizedSample
from app.adapters.product_urls import validate_product_url
from app.api_errors import utc_timestamp

MISSING_TOKENS = {"", "null", "none", "nil", "na", "n/a", "-", "—", "未知"}

FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "item_id": ("item_id", "id", "商品id", "商品ID"),
    "title": ("title", "商品标题", "标题"),
    "url": ("url", "detail_url", "link", "商品链接", "链接", "原链接"),
    "cover_url": ("cover_url",),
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
    require_observed_at: bool = False,
) -> NormalizedSample:
    """Convert one raw CSV/JSON object into a NormalizedSample."""
    item_id = parse_optional_str(_pick_raw(raw, "item_id"))
    title = parse_optional_str(_pick_raw(raw, "title"))
    raw_url = _pick_raw(raw, "url")
    url = None if _is_missing(raw_url) else validate_product_url(raw_url, "url")
    raw_cover_url = _pick_raw(raw, "cover_url")
    cover_url = None if _is_missing(raw_cover_url) else validate_product_url(raw_cover_url, "cover_url")
    if not item_id or not title or not url:
        raise ValueError("每条样本必须包含 item_id（商品ID）、title（标题）和 url（链接）")

    observed_at = parse_optional_str(_pick_raw(raw, "observed_at"))
    if require_observed_at:
        observed_at = utc_timestamp(observed_at or "")
    elif not observed_at:
        observed_at = fallback_observed_at or datetime.now(UTC).isoformat()

    source = parse_optional_str(_pick_raw(raw, "source")) or default_source
    is_demo_raw = _pick_raw(raw, "is_demo")
    is_demo = parse_bool(is_demo_raw, default=default_is_demo)

    return NormalizedSample(
        item_id=item_id,
        title=title,
        url=url,
        cover_url=cover_url,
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
    fallback_ts = datetime.now(UTC).isoformat()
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
    require_observed_at: bool = False,
) -> list[NormalizedSample]:
    """Normalize a list of JSON record dicts into NormalizedSample items."""
    if not records:
        raise ValueError("JSON 样本列表为空")
    fallback_ts = datetime.now(UTC).isoformat()
    return [
        normalize_raw_record(
            rec,
            default_source=default_source,
            default_is_demo=default_is_demo,
            fallback_observed_at=fallback_ts,
            require_observed_at=require_observed_at,
        )
        for rec in records
    ]


def parse_json_bytes(
    content: bytes,
    *,
    default_source: str = "json_import",
    default_is_demo: bool = False,
    require_observed_at: bool = False,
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
        require_observed_at=require_observed_at,
    )



def _v1_string(value: Any, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} 必须为字符串")
    return value.strip() or None


def _v1_integer(value: Any, field: str) -> int | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if type(value) is int:
        number = value
    elif isinstance(value, str) and re.fullmatch(r"[0-9]+", value.strip()):
        number = int(value)
    else:
        raise ValueError(f"{field} 必须为非负整数")
    if not 0 <= number <= 2**63 - 1:
        raise ValueError(f"{field} 超出整数范围")
    return number


def _v1_yuan_to_fen(value: Any) -> int | None:
    if value is None:
        return None
    if type(value) is bool:
        raise ValueError("price 必须为非负数字")
    if isinstance(value, str):
        text = value.strip().replace(",", "").lstrip("¥￥$")
        if not text or text.lower() in MISSING_TOKENS:
            return None
    else:
        text = str(value)
    try:
        amount = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError("price 必须为非负数字") from exc
    if not amount.is_finite() or amount < 0:
        raise ValueError("price 必须为非负数字")
    fen = int((amount * 100).quantize(Decimal(1)))
    if fen > 2**63 - 1:
        raise ValueError("price 超出整数范围")
    return fen


def _v1_price_fen(row: dict[str, Any]) -> int | None:
    raw_fen = row.get("price_fen")
    if raw_fen is not None and not (isinstance(raw_fen, str) and not raw_fen.strip()):
        return _v1_integer(raw_fen, "price_fen")
    if "price" in row:
        return _v1_yuan_to_fen(row.get("price"))
    return None


def normalize_v1_observation(
    row: Any, *, source: str, is_demo: bool, observed_at: str, allow_legacy_aliases: bool = False,
) -> NormalizedSample:
    if not isinstance(row, dict) or None in row:
        raise ValueError("商品行格式无效")
    item_id = _v1_string(row.get("item_id"), "item_id")
    title = _v1_string(row.get("title"), "title")
    raw_url = row.get("listing_url")
    if allow_legacy_aliases and (raw_url is None or isinstance(raw_url, str) and not raw_url.strip()):
        raw_url = row.get("url")
    url = validate_product_url(raw_url, "listing_url")
    if not item_id or not title or not url:
        raise ValueError("每条样本必须包含 item_id、title 和 listing_url")
    price_fen = _v1_price_fen(row) if allow_legacy_aliases else _v1_integer(row.get("price_fen"), "price_fen")
    row_observed_at = _v1_string(row.get("observed_at"), "observed_at")
    return NormalizedSample(
        item_id=item_id,
        title=title,
        url=url,
        seller_id=_v1_string(row.get("seller_id"), "seller_id"),
        price=price_fen / 100 if price_fen is not None else None,
        price_fen=price_fen,
        want_count=_v1_integer(row.get("want_count"), "want_count"),
        view_count=_v1_integer(row.get("view_count"), "view_count"),
        description=_v1_string(row.get("description"), "description"),
        cover_url=validate_product_url(row.get("cover_url"), "cover_url"),
        source=source,
        observed_at=utc_timestamp(row_observed_at) if row_observed_at else observed_at,
        matched_keywords=parse_keywords(row.get("matched_keywords")) if allow_legacy_aliases else [],
        is_demo=is_demo,
    )


def parse_v1_import(
    content: bytes, *, file_format: str, source: str, is_demo: bool, observed_at: str
) -> list[NormalizedSample]:
    """Read the documented observation rows without allowing row-level dataset/source overrides."""
    text = content.decode("utf-8-sig")
    if file_format == "csv":
        reader = csv.DictReader(io.StringIO(text), strict=True)
        if reader.fieldnames is None:
            raise ValueError("CSV 文件缺少表头")
        records = list(reader)
    else:
        records = json.loads(text)
        if not isinstance(records, list):
            raise ValueError("JSON 必须是商品对象数组")
    if not records:
        raise ValueError("文件中没有商品行")

    samples = []
    for index, row in enumerate(records, start=1):
        try:
            samples.append(normalize_v1_observation(
                row, source=source, is_demo=is_demo, observed_at=observed_at, allow_legacy_aliases=True,
            ))
        except ValueError as exc:
            raise ValueError(f"商品行 {index}: {exc}") from exc
    return samples
