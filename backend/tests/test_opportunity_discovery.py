"""TDD tests for the Xianyu opportunity discovery radar, explore planner, and AI brief."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import quote

import pytest

from app.adapters.collector_base import NormalizedSample
from app.db import get_connection
from app.services.ingestion_service import BatchMetadata, ingest_samples

DISCOVERY_URL = "/api/v1/opportunity-discovery"
EXPLORE_PLAN_URL = "/api/v1/opportunity-discovery/explore-plan"
AI_BRIEF_URL = "/api/v1/opportunity-discovery/ai-brief"
BROWSER_SAMPLES_URL = "/api/v1/browser-market/samples"


def _save_browser(client, keyword: str, observed_at: datetime, items: list[dict]) -> dict:
    resp = client.post(
        BROWSER_SAMPLES_URL,
        json={
            "page_url": f"https://www.goofish.com/search?q={quote(keyword)}",
            "observed_at": observed_at.isoformat(),
            "items": items,
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _insert_model(
    db_path,
    *,
    name: str,
    category: str = "llm",
    aliases: list[str] | None = None,
    keywords: list[str] | None = None,
    is_integrated: bool = False,
    monitoring_enabled: bool = True,
) -> int:
    import json

    now = datetime.now(UTC).isoformat()
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO monitored_models (
                name, category, aliases_json, keywords_json, is_integrated, monitoring_enabled,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                name,
                category,
                json.dumps(aliases or [], ensure_ascii=False),
                json.dumps(keywords or [name], ensure_ascii=False),
                int(is_integrated),
                int(monitoring_enabled),
                now,
                now,
            ),
        )
        return int(cur.lastrowid)


def test_discovery_empty_database_returns_clean_contract(client):
    resp = client.get(DISCOVERY_URL)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["window_days"] == 7
    assert data["generated_at"]
    assert data["summary"] == {
        "total_items": 0,
        "total_sources": 0,
        "items_with_growth": 0,
        "detected_models_count": 0,
        "unmonitored_opportunity_models": 0,
        "business_models_count": 0,
    }
    assert data["rising_listings"] == []
    assert data["model_heat_board"] == []
    assert data["recommended_models_to_launch"] == []
    assert data["recommended_services_to_expand"] == []
    assert data["emerging_keywords"] == []
    assert len(data["business_models"]) == 6
    by_key = {b["key"]: b for b in data["business_models"]}
    assert set(by_key.keys()) == {
        "model_api_quota",
        "custom_generation",
        "course_tutorial",
        "materials_prompts",
        "deployment_workflow",
        "account_sharing",
    }
    assert by_key["account_sharing"]["risk_level"] == "high"
    assert by_key["account_sharing"]["risk_note"]

    plan_resp = client.post(EXPLORE_PLAN_URL, json={})
    assert plan_resp.status_code == 200, plan_resp.text
    plan = plan_resp.json()
    assert plan["mode"] == "all"
    assert len(plan["keywords"]) == 8
    assert plan["skipped_recent_count"] == 0
    assert plan["total_pool_size"] >= 8

    brief_resp = client.post(AI_BRIEF_URL, json={"days": 7, "use_ai": False})
    assert brief_resp.status_code == 200, brief_resp.text
    brief = brief_resp.json()
    assert brief["generator_source"] == "heuristic_radar"
    assert brief["headline"]
    assert isinstance(brief["risk_reminders"], list) and len(brief["risk_reminders"]) >= 1
    assert isinstance(brief["next_explore_keywords"], list) and len(brief["next_explore_keywords"]) >= 1


def test_discovery_validation_rejects_invalid_params(client):
    assert client.get(DISCOVERY_URL, params={"days": 0}).status_code == 422
    assert client.get(DISCOVERY_URL, params={"days": 31}).status_code == 422
    assert client.post(EXPLORE_PLAN_URL, json={"mode": "invalid"}).status_code == 422
    assert client.post(EXPLORE_PLAN_URL, json={"max_keywords": 0}).status_code == 422
    assert client.post(EXPLORE_PLAN_URL, json={"max_keywords": 25}).status_code == 422
    assert client.post(EXPLORE_PLAN_URL, json={"exclude_recent_hours": 200}).status_code == 422
    assert client.post(AI_BRIEF_URL, json={"days": 40}).status_code == 422


def test_percentile_fen_uses_open_source_study_index_formula():
    from app.services.opportunity_discovery_service import percentile_fen

    assert percentile_fen([], 0.5) is None
    assert percentile_fen([990], 0.25) == 990
    assert percentile_fen([990], 0.75) == 990
    # sorted_fen[int(p * (len(sorted_fen) - 1) + 0.5)]
    vals = [100, 200, 300, 400, 500]
    assert percentile_fen(vals, 0.25) == 200
    assert percentile_fen(vals, 0.50) == 300
    assert percentile_fen(vals, 0.75) == 400
    vals4 = [100, 200, 300, 900]
    assert percentile_fen(vals4, 0.25) == 200  # int(0.25*3 + 0.5) = 1
    assert percentile_fen(vals4, 0.50) == 300  # int(0.5*3 + 0.5) = 2
    assert percentile_fen(vals4, 0.75) == 300  # int(0.75*3 + 0.5) = 2


def test_discovery_rising_models_business_models_and_exclusions(client, test_settings):
    now = datetime.now(UTC) - timedelta(minutes=5)
    six_hours_ago = now - timedelta(hours=6)
    four_days_ago = now - timedelta(days=4)

    # Seed monitored models: Seedance (connected), DeepSeek (monitored, not connected)
    seedance_id = _insert_model(
        test_settings.db_path,
        name="Seedance",
        category="video",
        aliases=["即梦"],
        keywords=["Seedance 视频生成"],
        is_integrated=True,
        monitoring_enabled=True,
    )
    deepseek_id = _insert_model(
        test_settings.db_path,
        name="DeepSeek",
        category="llm",
        aliases=["DeepSeek R1"],
        keywords=["DeepSeek API"],
        is_integrated=False,
        monitoring_enabled=True,
    )

    # Register an operator-owned listing (item 9999) so we verify it is excluded
    with get_connection(test_settings.db_path) as conn:
        draft_id = conn.execute(
            """
            INSERT INTO listing_drafts (
                model_id, version_label, title, price_display, body, created_at, updated_at
            ) VALUES (?, 'V1', 'Own Seedance Listing', '19.9', 'Body', ?, ?)
            """,
            (seedance_id, now.isoformat(), now.isoformat()),
        ).lastrowid
        conn.execute(
            """
            INSERT INTO published_listings (
                draft_id, model_id, xianyu_url, draft_title_snapshot, draft_version_snapshot,
                published_at, created_at, updated_at
            ) VALUES (?, ?, 'https://www.goofish.com/item?id=9999', 'Own', 'V1', ?, ?, ?)
            """,
            (draft_id, seedance_id, now.isoformat(), now.isoformat(), now.isoformat()),
        )

    # Earlier baseline 4 days ago (older established item -> not is_new_rising)
    _save_browser(
        client,
        "Seedance",
        four_days_ago,
        [
            {"item_id": "1001", "title": "Seedance API 额度 无需账号 官方直连", "seller_id": "s1", "price_fen": 1990, "want_count": 40, "view_count": 500},
        ],
    )

    # 6 hours ago baseline scan for 24h delta items
    _save_browser(
        client,
        "可灵",
        six_hours_ago,
        [
            {"item_id": "2001", "title": "可灵 AI 视频代生成 漫剧分镜 高清直出 按条计费", "seller_id": "s2", "price_fen": 1500, "want_count": 10, "view_count": 120},
            {"item_id": "2002", "title": "可灵 视频代生成 短视频漫剧分镜 定制出片", "seller_id": "s3", "price_fen": 2500, "want_count": 20, "view_count": 180},
            # Monotonicity drop test (wants drop 30 -> 10 => delta must be None)
            {"item_id": "2003", "title": "Kling 视频生成 提示词合集 资料包", "seller_id": "s4", "price_fen": 990, "want_count": 30, "view_count": 210},
        ],
    )

    # Current scan with growth + diverse models & business models
    _save_browser(
        client,
        "可灵",
        now,
        [
            {"item_id": "2001", "title": "可灵 AI 视频代生成 漫剧分镜 高清直出 按条计费", "seller_id": "s2", "price_fen": 1500, "want_count": 35, "view_count": 320},
            {"item_id": "2002", "title": "可灵 视频代生成 短视频漫剧分镜 定制出片", "seller_id": "s3", "price_fen": 2500, "want_count": 26, "view_count": 240},
            {"item_id": "2003", "title": "Kling 视频生成 提示词合集 资料包", "seller_id": "s4", "price_fen": 990, "want_count": 10, "view_count": 250},
            # Operator own item -> must be excluded!
            {"item_id": "9999", "title": "Seedance 自己上架的商品", "seller_id": "me", "price_fen": 1990, "want_count": 999, "view_count": 9999},
        ],
    )

    _save_browser(
        client,
        "AI 教程",
        now,
        [
            # New rising dark horse (seen within 72h, high wants, no prior baseline)
            {"item_id": "3001", "title": "Claude Code 接入配置 远程环境部署 调试服务", "seller_id": "s5", "price_fen": 4900, "want_count": 48, "view_count": 600},
            {"item_id": "3002", "title": "DeepSeek R1 实战教程 零基础保姆级陪跑训练营", "seller_id": "s6", "price_fen": 2990, "want_count": 62, "view_count": 880},
            {"item_id": "3003", "title": "Midjourney 提示词大全 Prompt 词库 资料包", "seller_id": "s7", "price_fen": 990, "want_count": 55, "view_count": 720},
            {"item_id": "3004", "title": "ChatGPT Plus 成品账号 会员拼车 独享车位", "seller_id": "s8", "price_fen": 3900, "want_count": 110, "view_count": 1500},
            # Spam/blacklisted terms in title to verify snowball filtering
            {"item_id": "3005", "title": "ComfyUI 本地部署 漫剧分镜 整合包 翻墙 梯子 白嫖 微信私聊", "seller_id": "s9", "price_fen": 5900, "want_count": 32, "view_count": 400},
        ],
    )

    # Also ingest a non-demo standard market run (file_import) and a DEMO run (must be excluded!)
    ingest_samples(
        test_settings.db_path,
        samples=[
            NormalizedSample(
                item_id="4001",
                title="Cursor 配置教程 规则提示词 实战课",
                url="https://www.goofish.com/item?id=4001",
                seller_id="s10",
                price=19.9,
                price_fen=1990,
                want_count=24,
                view_count=300,
                source="manual_import",
                observed_at=now.isoformat(),
                matched_keywords=["Cursor"],
            )
        ],
        trigger_type="file_import",
        source="manual_import",
        is_demo=False,
        batch=BatchMetadata(observed_at=now.isoformat()),
    )
    ingest_samples(
        test_settings.db_path,
        samples=[
            NormalizedSample(
                item_id="5001",
                title="Sora 演示数据 不应出现在商机雷达",
                url="https://www.goofish.com/item?id=5001",
                seller_id="demo_s",
                price=9.9,
                price_fen=990,
                want_count=999,
                view_count=9999,
                source="demo_fixture",
                observed_at=now.isoformat(),
                matched_keywords=["Sora"],
            )
        ],
        trigger_type="offline_fixture",
        source="demo_fixture",
        is_demo=True,
        batch=BatchMetadata(observed_at=now.isoformat()),
    )

    resp = client.get(DISCOVERY_URL, params={"days": 7})
    assert resp.status_code == 200, resp.text
    data = resp.json()

    # Exclusions check: 9999 (own) and 5001 (demo) excluded; 1001, 2001..2003, 3001..3005, 4001 included = 10 items
    rising_ids = {item["item_id"] for item in data["rising_listings"]}
    assert "9999" not in rising_ids
    assert "5001" not in rising_ids
    assert "4001" in rising_ids
    assert data["summary"]["total_items"] == 10
    assert data["summary"]["items_with_growth"] == 2  # 2001 (+25) and 2002 (+6)
    assert data["summary"]["business_models_count"] == 6

    # Check rising_listings ordering & signal tags
    rising = data["rising_listings"]
    assert rising[0]["item_id"] == "2001"
    assert rising[0]["want_delta_24h"] == 25
    assert rising[0]["want_growth_rate"] == 2.5
    assert rising[0]["signal_tag"] == "24h飙升"
    assert rising[0]["business_model"] == "custom_generation"
    assert rising[1]["item_id"] == "2002"
    assert rising[1]["want_delta_24h"] == 6
    assert rising[1]["signal_tag"] == "24h飙升"

    by_item = {item["item_id"]: item for item in rising}
    assert by_item["2003"]["want_delta_24h"] is None  # monotonic drop rejected
    assert by_item["3001"]["signal_tag"] == "新起量黑马"
    assert by_item["3001"]["is_new_rising"] is True
    assert by_item["3001"]["detected_models"] == ["Claude Code"]  # longest span beats bare Claude!
    assert by_item["1001"]["signal_tag"] == "高热存量"
    assert by_item["1001"]["is_new_rising"] is False
    # Negated "无需账号" must stay model_api_quota, NOT account_sharing!
    assert by_item["1001"]["business_model"] == "model_api_quota"
    assert by_item["3004"]["business_model"] == "account_sharing"
    assert by_item["3001"]["business_model"] == "deployment_workflow"
    assert by_item["3002"]["business_model"] == "course_tutorial"
    assert by_item["3003"]["business_model"] == "materials_prompts"

    # Check model_heat_board statuses, percentiles, and Claude Code vs Claude separation
    models_by_name = {m["model_name"]: m for m in data["model_heat_board"]}
    assert "Seedance" in models_by_name
    assert models_by_name["Seedance"]["status"] == "connected"
    assert models_by_name["Seedance"]["monitored_model_id"] == str(seedance_id)
    assert "DeepSeek" in models_by_name
    assert models_by_name["DeepSeek"]["status"] == "monitored"
    assert models_by_name["DeepSeek"]["monitored_model_id"] == str(deepseek_id)
    assert "Claude Code" in models_by_name
    assert "Claude" not in models_by_name  # "Claude Code" span should NOT double-count "Claude"
    assert models_by_name["Claude Code"]["status"] == "unmonitored"
    assert models_by_name["Claude Code"]["monitored_model_id"] is None

    kling = next(m for m in data["model_heat_board"] if "可灵" in m["model_name"])
    assert kling["status"] == "unmonitored"
    assert kling["category"] == "video_generation"
    assert kling["item_count"] == 3
    assert kling["seller_count"] == 3
    assert kling["want_total"] == 71  # 35 + 26 + 10
    assert kling["want_delta_24h_total"] == 31  # 25 + 6
    assert kling["price_p25_fen"] == 1500  # sorted [990, 1500, 2500] -> idx int(0.25*2+0.5)=1
    assert kling["price_p50_fen"] == 1500  # idx 1
    assert kling["price_p75_fen"] == 2500  # idx int(0.75*2+0.5)=2
    assert len(kling["top_items"]) == 3

    # Check recommended_models_to_launch excludes connected Seedance and prioritizes unmonitored/monitored
    rec_model_names = [r["model_name"] for r in data["recommended_models_to_launch"]]
    assert "Seedance" not in rec_model_names
    assert any("可灵" in name for name in rec_model_names)
    assert all(len(r["suggested_keywords"]) >= 1 for r in data["recommended_models_to_launch"])

    # Check business_models & recommended_services_to_expand excludes account_sharing
    bm_by_key = {b["key"]: b for b in data["business_models"]}
    assert bm_by_key["account_sharing"]["risk_level"] == "high"
    assert bm_by_key["account_sharing"]["item_count"] == 1
    assert bm_by_key["custom_generation"]["item_count"] == 2
    assert bm_by_key["materials_prompts"]["item_count"] == 2  # 2003 + 3003
    assert bm_by_key["deployment_workflow"]["item_count"] == 2  # 3001 + 3005

    rec_service_keys = [s["business_model_key"] for s in data["recommended_services_to_expand"]]
    assert "account_sharing" not in rec_service_keys
    assert "model_api_quota" not in rec_service_keys
    assert len(rec_service_keys) >= 3
    assert all(s["risk_level"] != "high" for s in data["recommended_services_to_expand"])
    assert all(s["suggested_entry"] for s in data["recommended_services_to_expand"])

    # Check emerging_keywords snowball mines "漫剧分镜" and filters blacklist words
    em_kws = [k["keyword"] for k in data["emerging_keywords"]]
    assert any("漫剧分镜" in kw for kw in em_kws)
    forbidden = ("翻墙", "梯子", "白嫖", "微信", "私聊", "账号", "拼车")
    for kw in em_kws:
        assert not any(bad in kw.lower() for bad in forbidden), f"blacklisted keyword leaked: {kw}"


def test_opportunity_score_rewards_lower_seller_saturation(client):
    now = datetime.now(UTC) - timedelta(minutes=2)
    # Niche model (Veo): 2 sellers, total wants = 120
    _save_browser(
        client,
        "Veo",
        now,
        [
            {"item_id": "6001", "title": "Veo3 视频代生成 高清出片", "seller_id": "v1", "price_fen": 2900, "want_count": 60},
            {"item_id": "6002", "title": "Veo3 视频生成 定制漫剧", "seller_id": "v2", "price_fen": 3900, "want_count": 60},
        ],
    )
    # Crowded model (Sora): 10 sellers, same total wants = 120 (12 each)
    _save_browser(
        client,
        "Sora",
        now,
        [
            {"item_id": str(6100 + i), "title": f"Sora 视频生成 代跑 {i}", "seller_id": f"sora_s{i}", "price_fen": 1900, "want_count": 12}
            for i in range(10)
        ],
    )

    board = client.get(DISCOVERY_URL).json()["model_heat_board"]
    by_key = {m["model_key"]: m for m in board}
    assert by_key["veo"]["want_total"] == by_key["sora"]["want_total"] == 120
    assert by_key["veo"]["seller_count"] == 2
    assert by_key["sora"]["seller_count"] == 10
    assert by_key["veo"]["opportunity_score"] > by_key["sora"]["opportunity_score"]


def test_explore_plan_skips_recent_scans_respects_mode_and_falls_back_to_stalest(client):
    now = datetime.now(UTC) - timedelta(minutes=5)
    # First inspect the full models pool
    initial_models = client.post(
        EXPLORE_PLAN_URL,
        json={"mode": "models", "max_keywords": 20, "exclude_recent_hours": 6},
    ).json()
    assert initial_models["mode"] == "models"
    assert all(k["category"] in ("model", "snowball") for k in initial_models["keywords"])
    first_kw = initial_models["keywords"][0]["keyword"]

    # Mark first_kw as scanned 1 hour ago
    _save_browser(
        client,
        first_kw,
        now - timedelta(hours=1),
        [
            {"item_id": "7001", "title": f"{first_kw} 漫剧分镜 定制", "seller_id": "s1", "price_fen": 1990, "want_count": 40},
            {"item_id": "7002", "title": f"{first_kw} 漫剧分镜 出片", "seller_id": "s2", "price_fen": 2990, "want_count": 50},
        ],
    )

    after_scan = client.post(
        EXPLORE_PLAN_URL,
        json={"mode": "models", "max_keywords": 8, "exclude_recent_hours": 6},
    ).json()
    returned_kws = [k["keyword"] for k in after_scan["keywords"]]
    assert first_kw not in returned_kws
    assert after_scan["skipped_recent_count"] >= 1

    # Business models mode returns business_model / snowball keywords
    bm_plan = client.post(
        EXPLORE_PLAN_URL,
        json={"mode": "business_models", "max_keywords": 6, "exclude_recent_hours": 6},
    ).json()
    assert bm_plan["mode"] == "business_models"
    assert len(bm_plan["keywords"]) == 6
    assert all(k["category"] in ("business_model", "snowball") for k in bm_plan["keywords"])

    # Scan ALL keywords in business_models pool with different timestamps to test stalest fallback
    full_bm = client.post(
        EXPLORE_PLAN_URL,
        json={"mode": "business_models", "max_keywords": 20, "exclude_recent_hours": 0},
    ).json()
    assert any(k["category"] == "snowball" and "漫剧分镜" in k["keyword"] for k in full_bm["keywords"])

    stalest_kw = full_bm["keywords"][-1]["keyword"]
    for idx, entry in enumerate(full_bm["keywords"]):
        kw = entry["keyword"]
        # Give stalest_kw the oldest scan timestamp (3 hours ago), others 10..30 mins ago
        ts = now - timedelta(hours=3) if kw == stalest_kw else now - timedelta(minutes=10 + idx)
        _save_browser(
            client,
            kw,
            ts,
            [{"item_id": str(8000 + idx), "title": f"{chr(65 + idx)}{chr(97 + idx)} 99", "seller_id": f"b{idx}", "price_fen": 990, "want_count": 5}],
        )

    fallback_plan = client.post(
        EXPLORE_PLAN_URL,
        json={"mode": "business_models", "max_keywords": 3, "exclude_recent_hours": 6},
    ).json()
    assert len(fallback_plan["keywords"]) == 3
    assert fallback_plan["skipped_recent_count"] == fallback_plan["total_pool_size"]
    assert fallback_plan["keywords"][0]["keyword"] == stalest_kw
    assert "复探" in fallback_plan["keywords"][0]["reason"] or "已扫描" in fallback_plan["keywords"][0]["reason"]


def test_rising_cap_at_30_and_non_browser_market_delta_fallback(client, test_settings):
    now = datetime.now(UTC) - timedelta(minutes=5)
    six_hours_ago = now - timedelta(hours=6)

    # 2 non-browser market runs 6 hours apart -> delta should still be computed
    ingest_samples(
        test_settings.db_path,
        samples=[
            NormalizedSample(
                item_id="11001",
                title="Dify 工作流部署 私有化搭建",
                url="https://www.goofish.com/item?id=11001",
                seller_id="m1",
                price=99.0,
                price_fen=9900,
                want_count=12,
                view_count=100,
                source="authorized_feed",
                observed_at=six_hours_ago.isoformat(),
                matched_keywords=["Dify"],
            )
        ],
        trigger_type="authorized_feed",
        source="authorized_feed",
        is_demo=False,
        batch=BatchMetadata(observed_at=six_hours_ago.isoformat()),
    )
    ingest_samples(
        test_settings.db_path,
        samples=[
            NormalizedSample(
                item_id="11001",
                title="Dify 工作流部署 私有化搭建",
                url="https://www.goofish.com/item?id=11001",
                seller_id="m1",
                price=99.0,
                price_fen=9900,
                want_count=27,
                view_count=220,
                source="authorized_feed",
                observed_at=now.isoformat(),
                matched_keywords=["Dify"],
            )
        ],
        trigger_type="authorized_feed",
        source="authorized_feed",
        is_demo=False,
        batch=BatchMetadata(observed_at=now.isoformat()),
    )

    # Add 35 browser items so total is 36 -> rising_listings must cap at 30
    _save_browser(
        client,
        "DeepSeek",
        now,
        [
            {
                "item_id": str(12000 + i),
                "title": f"DeepSeek API 额度 套餐 {i}",
                "seller_id": f"ds_{i}",
                "price_fen": None if i == 0 else 1000 + i * 100,
                "want_count": None if i == 0 else i,
            }
            for i in range(35)
        ],
    )

    data = client.get(DISCOVERY_URL).json()
    assert data["summary"]["total_items"] == 36
    assert len(data["rising_listings"]) == 30
    assert data["rising_listings"][0]["item_id"] == "11001"
    assert data["rising_listings"][0]["want_delta_24h"] == 15
    assert data["rising_listings"][0]["signal_tag"] == "24h飙升"


def test_ai_brief_openai_mode_and_safe_fallback(client, test_settings, monkeypatch):
    now = datetime.now(UTC) - timedelta(minutes=2)
    _save_browser(
        client,
        "可灵",
        now,
        [
            {"item_id": "9001", "title": "可灵 视频代生成 漫剧分镜 定制", "seller_id": "k1", "price_fen": 1990, "want_count": 88},
            {"item_id": "9002", "title": "ChatGPT 成品账号 拼车合租", "seller_id": "k2", "price_fen": 2990, "want_count": 77},
        ],
    )

    # 1. Heuristic mode when no API key is configured
    heuristic = client.post(AI_BRIEF_URL, json={"days": 7, "use_ai": True}).json()
    assert heuristic["generator_source"] == "heuristic_radar"
    assert heuristic["headline"]
    assert any("可灵" in line for line in heuristic["model_launch_advice"])
    assert any("账号" in line or "拼车" in line for line in heuristic["risk_reminders"])
    assert len(heuristic["next_explore_keywords"]) >= 1

    # 2. Configure AI key and mock OpenAI response
    with get_connection(test_settings.db_path) as conn:
        conn.execute(
            "UPDATE ai_settings SET base_url = 'https://api.example.test/v1', api_key = 'sk-test-key', model_name = 'gpt-4o-mini' WHERE id = 1"
        )

    from app.services import opportunity_discovery_service as ods

    class _FakeClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.chat = SimpleNamespace(
                completions=SimpleNamespace(create=self._create)
            )

        def _create(self, **kwargs):
            content = (
                '{"headline": "视频代跑与新模型窗口打开",'
                '"model_launch_advice": ["优先接入可灵视频生成模型，竞争少且需求高"],'
                '"service_expansion_advice": ["扩展漫剧分镜按单代跑套餐"],'
                '"risk_reminders": ["严禁切入成品账号与会员拼车"],'
                '"next_explore_keywords": ["可灵 视频生成", "AI 提示词 资料"]}'
            )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
            )

    monkeypatch.setattr(ods, "OpenAI", _FakeClient)
    ai_resp = client.post(AI_BRIEF_URL, json={"days": 7, "use_ai": True})
    assert ai_resp.status_code == 200, ai_resp.text
    ai_data = ai_resp.json()
    assert ai_data["generator_source"] == "openai:gpt-4o-mini"
    assert ai_data["headline"] == "视频代跑与新模型窗口打开"
    assert ai_data["model_launch_advice"] == ["优先接入可灵视频生成模型，竞争少且需求高"]

    # 3. Safe fallback when OpenAI client raises
    class _BrokenClient:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(
                completions=SimpleNamespace(create=self._boom)
            )

        def _boom(self, **kwargs):
            raise RuntimeError("upstream timeout")

    monkeypatch.setattr(ods, "OpenAI", _BrokenClient)
    fallback_resp = client.post(AI_BRIEF_URL, json={"days": 7, "use_ai": True})
    assert fallback_resp.status_code == 200
    assert fallback_resp.json()["generator_source"] == "heuristic_radar"
