"""Recommend search terms using the offer and recent public listing titles."""

import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated
from unicodedata import normalize

from pydantic import BaseModel, StringConstraints

from app.db import get_connection, json_loads_list
from app.services.ingestion_service import BROWSER_MARKET
from app.services.normalization import normalize_term
from app.services.test_metrics_service import publication_item_ids

VIDEO_MODELS = ("Seedance", "即梦", "可灵", "Kling", "Veo", "Sora", "海螺", "Hailuo", "Runway", "Wan")
TEXT_MODELS = ("Claude Code", "Claude", "Codex", "ChatGPT", "GPT", "Gemini", "DeepSeek", "千问", "Qwen", "豆包")
VIDEO_WORDS = ("视频生成", "视频代生成", "图生视频", "文生视频", "视频 API", "代跑", "按次", "单条", "直出", "出片", "视频额度")
API_WORDS = ("API 接口", "API 中转", "调用额度", "按量", "接口配置", "API 额度", "模型接入", "接入", "中转", "额度")
MARKET_SLANG = ("口子", "满血", "通道", "秒发", "代跑", "直出", "出片", "按次", "包月", "积分", "单条")
EXCLUSION_OPTIONS = ("教程", "课程", "资料", "账号", "代跑", "包月", "接入", "代生成")
HASHTAG = re.compile(r"[#＃]([\w.\-]{2,18})(?![\w.\-])")
SENTENCE_BREAK = re.compile(r"[，,。；;！!？?\n]+")
GENERIC_TAGS = {"ai", "aigc", "闲鱼", "热门", "推荐", "原创", "包邮"}


class KeywordRequest(BaseModel):
    need: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""
    seed: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = ""


def compact(text: str) -> str:
    return normalize_term(text).replace(" ", "")


def mentions(text: str, term: str) -> bool:
    token = compact(term)
    if not token:
        return False
    if token.isascii():
        # Match model versions such as Veo3 while keeping short names out of other words.
        name = r"\s*".join(re.escape(part) for part in normalize_term(term).split())
        end = r"(?![a-z0-9]|\.[0-9])" if token[-1].isdigit() else r"(?![a-z])"
        return bool(re.search(rf"(?<![a-z0-9]){name}{end}", normalize_term(text)))
    return token in compact(text)


def _market_rows(db_path: Path) -> tuple[list[dict], list[tuple[str, list[str], str]]]:
    cutoff = (datetime.now(UTC) - timedelta(days=14)).isoformat()
    with get_connection(db_path) as conn:
        conn.execute("BEGIN")
        own = publication_item_ids(conn)
        rows = conn.execute(
            """WITH ranked AS (
                SELECT po.item_id, po.title, po.url, po.seller_id, po.want_count,
                       po.observed_at, ROW_NUMBER() OVER (
                           PARTITION BY po.item_id ORDER BY po.observed_at DESC, po.id DESC
                       ) AS newest
                FROM product_observations po JOIN collection_runs cr ON cr.id = po.run_id
                WHERE po.is_demo = 0 AND cr.is_demo = 0 AND cr.status = 'success' AND cr.trigger_type = ?
                    AND po.observed_at >= ?
            )
            SELECT * FROM ranked WHERE newest = 1 ORDER BY observed_at DESC, item_id LIMIT 3000""",
            (BROWSER_MARKET, cutoff),
        ).fetchall()
        models = [
            (row["name"], json_loads_list(row["aliases_json"]), row["category"])
            for row in conn.execute("SELECT name, aliases_json, category FROM monitored_models")
        ]
    return [
        {**dict(row), "url": f"https://www.goofish.com/item?id={row['item_id']}"}
        for row in rows if row["item_id"] not in own and re.fullmatch(r"[1-9][0-9]{0,31}", row["item_id"])
    ], models


def _topic(need: str, seed: str, models: list[tuple[str, list[str], str]]) -> tuple[str, list[str], str]:
    source_text = need or seed
    catalogue = [
        *models,
        *((model, [], "video") for model in VIDEO_MODELS),
        *((model, [], "llm") for model in TEXT_MODELS),
    ]
    matches = []
    for name, aliases, category in catalogue:
        matched = [alias for alias in [name, *aliases] if mentions(source_text, alias)]
        if matched:
            matched_label = max(matched, key=lambda alias: len(compact(alias)))
            matches.append((len(compact(matched_label)), matched_label, name, aliases, category))
    if matches:
        _, matched_label, name, aliases, category = max(matches, key=lambda match: match[0])
        if "seedance" in compact(matched_label) or "seedance" in compact(name):
            version = re.search(
                r"(?i)(?<![a-z0-9])seedance\s*(\d+(?:\.\d+)+)(?![0-9]|\.[0-9])",
                normalize("NFKC", source_text),
            )
            if version:
                name = f"Seedance {version[1]}"
                return name, [name], "video"
        return matched_label, [name, *aliases], category

    if re.search(r"视频|出片|图生|文生|分镜", source_text):
        return "视频生成", list(VIDEO_WORDS), "video"
    if re.search(r"接口|调用|额度|中转|(?<![a-z])api(?![a-z])", source_text, re.IGNORECASE):
        return "大模型 API", list(API_WORDS), "llm"
    anchor = SENTENCE_BREAK.split(source_text)[0]
    anchor = re.sub(r"^(?:(?:我|帮我)?想(?:要)?(?:在闲鱼)?(?:卖|上架)|我做的是|我在做|帮我(?:找|推荐))\s*", "", anchor)
    anchor = re.sub(r"(?:的关键词|关键词推荐|怎么找关键词)$", "", anchor).strip()
    return anchor[:30], [anchor[:30]] if anchor else [], "other"


def _suggestion_state(rows: list[dict], *, literal: str, label: str, category: str) -> dict:
    matches = sorted(rows, key=lambda row: (
        row["want_count"] if row["want_count"] is not None else -1, row["observed_at"]
    ), reverse=True)
    return {
        "keyword": literal,
        "phrase": label,
        "kind": category,
        "item_count": len(matches),
        "known_seller_count": len({row["seller_id"] for row in matches if row["seller_id"]}),
        "examples": [
            {key: row[key] for key in ("item_id", "title", "url", "want_count")} for row in matches[:2]
        ],
    }


def recommend_keywords(db_path: Path, payload: KeywordRequest) -> dict:
    market, models = _market_rows(db_path)
    topic, aliases, category = _topic(payload.need, payload.seed, models)
    if topic:
        rows = [row for row in market if any(mentions(row["title"], alias) for alias in aliases)]
    else:
        rows = market
    exclusions = [
        term for term in EXCLUSION_OPTIONS
        if re.search(rf"(?:不卖|不做|不要|排除|不需要)\s*{term}", payload.need)
    ]
    if exclusions:
        rows = [row for row in rows if not any(mentions(row["title"], term) for term in exclusions)]

    regular = VIDEO_WORDS if category == "video" else API_WORDS if category == "llm" else ()
    tags = Counter(
        tag for row in rows for tag in {
            compact(value) for value in HASHTAG.findall(row["title"])
        } if tag and not tag.isdecimal() and tag not in GENERIC_TAGS
    )
    observed_tags = [tag for tag, count in tags.most_common(30) if count >= 2]
    labels = dict.fromkeys((*regular, *MARKET_SLANG, *observed_tags))
    core = [_suggestion_state(rows, literal=topic, label=topic, category="core")] if topic else []
    results = []
    for phrase in labels:
        if mentions(topic, phrase) or any(mentions(phrase, term) for term in exclusions):
            continue
        matched = [row for row in rows if mentions(row["title"], phrase)]
        if not matched and phrase not in regular:
            continue
        query = f"{topic} {phrase}" if topic else phrase
        if topic and not topic.isascii() and category != "other" and topic in ("视频生成", "大模型 API"):
            query = phrase
        results.append(_suggestion_state(
            matched, literal=query, label=phrase,
            category="market_phrase" if matched else "candidate",
        ))

    results.sort(key=lambda row: (
        row["item_count"] == 0,
        not mentions(payload.need, row["phrase"]),
        -row["item_count"],
        -row["known_seller_count"],
    ))
    unique = {}
    for row in (*core, *results):
        unique.setdefault(compact(row["keyword"]), row)
    return {"topic": topic, "sample_count": len(rows), "window_days": 14, "items": list(unique.values())[:14]}
