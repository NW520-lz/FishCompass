"""TDD tests for viral listing breakdown, AI Agent same-style rewriting, and saving to drafts."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app


OFFER = {
    "capabilities": ["生成30s", "9图参考"],
    "price_fen": 1990,
    "billing_unit": "一条",
    "delivery_method": "发兑换码秘钥",
    "usage_limits": "并发30",
    "after_sales": "包售后，出问题必退货",
    "publication_requirements_confirmed": True,
}


def test_viral_rewrite_heuristic_sanitizes_risks_and_adapts_to_user_need(test_settings):
    with TestClient(create_app(test_settings)) as client:
        resp = client.post(
            "/api/v1/opportunity-discovery/rewrite-similar",
            json={
                "source_title": "【自动发货】Seedance2.0无限生成教程 | 手机电脑都能用 翻墙直连",
                "source_description": "一次购买终身无限使用，拍下秒发，加微信vx联系。",
                "source_price_fen": 100,
                "source_want_count": 509,
                "source_view_count": 4324,
                "business_model_label": "卖课 / 教程 / 陪跑训练营",
                "detected_models": ["Seedance / 即梦"],
                "user_need": "做成合规的 Seedance 30s 提示词与实操资料包，明码标价 19.9，强调新手易上手",
                "style": "hook_strong",
                "use_ai": False,
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()

        assert data["style"] == "hook_strong"
        assert data["target_model_id"] is None
        assert data["can_save_as_draft"] is False
        assert 1 <= len(data["title"]) <= 30
        assert len(data["alt_titles"]) >= 2
        assert all(1 <= len(t) <= 30 for t in data["alt_titles"])
        assert "19.9" in data["body"] or "提示词" in data["body"] or "新手" in data["body"]
        assert len(data["selling_points"]) >= 3
        assert data["cover_layout_notes"].strip()
        assert data["adaptation_notes"].strip()

        breakdown = data["breakdown"]
        assert breakdown["hook_analysis"].strip()
        assert breakdown["keyword_layout"].strip()
        assert breakdown["conversion_structure"].strip()
        assert any(term in " ".join(breakdown["risks_removed"]) for term in ("自动发货", "无限"))

        combined_copy = "\n".join([
            data["title"],
            *data["alt_titles"],
            data["body"],
            *data["selling_points"],
            data["cover_layout_notes"],
        ])
        for banned in ("翻墙", "微信", "vx", "自动发货", "秒发", "无限"):
            assert banned not in combined_copy.lower(), f"Found banned term {banned!r} in rewritten copy"
        assert data["compliance_warnings"], "Expected compliance warnings when risky terms were removed"


def test_viral_rewrite_with_bound_model_injects_offer_and_playbook_and_saves_draft(
    test_settings, monkeypatch
):
    from app.services import viral_rewrite_service

    captured_payloads: list[dict] = []

    def fake_call_rewrite_llm(_db_path, _system_prompt, user_payload):
        captured_payloads.append(user_payload)
        return (
            {
                "breakdown": {
                    "hook_analysis": "首句用「30秒人物一致不卡脸」直击创作者出片痛点。",
                    "keyword_layout": "前置 Seedance 2.5 + 30秒长视频 + 9图参考核心搜词。",
                    "conversion_structure": "痛点开场 -> 分辨率与参考图能力拆解 -> 明确引导拍前沟通。",
                    "risks_removed": ["已剔除「无限畅用」「低价引流标价」等失真表述"],
                },
                "title": "Seedance 2.5 30s视频生成 9图参考新手适用",
                "alt_titles": [
                    "Seedance 2.5 短视频分镜生成 9图参考并发30",
                    "即梦 Seedance 30s出片 兑换码秘钥清晰售后",
                ],
                "body": (
                    "做带货素材、漫剧分镜最怕人物翻车或排队卡顿？\n"
                    "围绕 30s 生成与 9 图参考稳定交付，按真实使用需求沟通确认细节。\n"
                    "点右下角【我想要】发你的出片场景，拍前沟通更省心。"
                ),
                "selling_points": [
                    "切中 30s 长视频与 9 图参考高热需求",
                    "支持生成30s、9图参考",
                    "发兑换码秘钥，包售后，出问题必退货",
                ],
                "cover_layout_notes": "第1行：Seedance 2.5 视频生成\n第2行：30s出片 · 9图参考\n第3行：发兑换码秘钥 · 拍前沟通",
                "adaptation_notes": "保留原爆款的痛点+参数对比节奏，替换为我方真实兑换码交付与售后条款。",
            },
            "xianyu-rewrite-agent:deepseek-chat",
        )

    monkeypatch.setattr(viral_rewrite_service, "_call_rewrite_llm", fake_call_rewrite_llm)

    with TestClient(create_app(test_settings)) as client:
        model_resp = client.post(
            "/api/v1/models",
            json={
                "name": "Seedance 视频生成",
                "category": "video_generation",
                "aliases": ["Seedance 2.5", "即梦"],
                "keywords": ["Seedance", "AI视频生成"],
                "monitoring_enabled": True,
                "integration_status": "connected",
            },
        )
        assert model_resp.status_code == 201, model_resp.text
        model_id = model_resp.json()["id"]

        offer_resp = client.put(f"/api/v1/models/{model_id}/offer", json=OFFER)
        assert offer_resp.status_code == 200, offer_resp.text
        offer_rev_id = offer_resp.json()["offer_revision_id"]

        rule_resp = client.post(
            f"/api/v1/models/{model_id}/playbook",
            json={"rule_type": "title_formula", "content": "标题前12字必须含 Seedance 2.5"},
        )
        assert rule_resp.status_code == 201

        rewrite_resp = client.post(
            "/api/v1/opportunity-discovery/rewrite-similar",
            json={
                "source_title": "11月Seedance2.5 30秒3.3一条 不卡脸不崩坏 30张图片参考",
                "source_price_fen": 95,
                "source_want_count": 244,
                "business_model_label": "代跑 / 代生成 / 定制出片出图",
                "detected_models": ["Seedance / 即梦"],
                "user_need": "突出我方并发30与9图参考能力，走合规兑换码交付",
                "style": "balanced",
                "target_model_id": model_id,
                "use_ai": True,
            },
        )
        assert rewrite_resp.status_code == 200, rewrite_resp.text
        rewritten = rewrite_resp.json()

        assert len(captured_payloads) == 1
        assert captured_payloads[0]["confirmed_offer"]["price_fen"] == 1990
        assert any("Seedance 2.5" in r for r in captured_payloads[0]["playbook_rules"])

        assert rewritten["generator_source"] == "xianyu-rewrite-agent:deepseek-chat"
        assert rewritten["target_model_id"] == model_id
        assert rewritten["offer_revision_id"] == offer_rev_id
        assert rewritten["can_save_as_draft"] is True
        assert "售价：¥19.90（一条）" in rewritten["body"]
        assert "交付方式：发兑换码秘钥" in rewritten["body"]

        save_resp = client.post(
            "/api/v1/opportunity-discovery/save-draft",
            json={
                "model_id": model_id,
                "title": rewritten["title"],
                "description": rewritten["body"],
                "selling_points": rewritten["selling_points"],
                "cover_layout_notes": rewritten["cover_layout_notes"],
                "generator_source": rewritten["generator_source"],
            },
        )
        assert save_resp.status_code == 201, save_resp.text
        saved = save_resp.json()
        assert saved["model_id"] == model_id
        assert saved["draft_id"]
        assert saved["revision_id"]

        draft_detail = client.get(f"/api/v1/drafts/{saved['draft_id']}").json()
        assert draft_detail["title"] == rewritten["title"]
        assert draft_detail["offer_revision_id"] == offer_rev_id
        assert draft_detail["cover_layout_notes"] == rewritten["cover_layout_notes"]
        assert "售价：¥19.90（一条）" in draft_detail["description"]


def test_viral_rewrite_validation_errors(test_settings):
    with TestClient(create_app(test_settings)) as client:
        bad_need = client.post(
            "/api/v1/opportunity-discovery/rewrite-similar",
            json={"source_title": "Seedance 2.5 视频生成", "user_need": ""},
        )
        assert bad_need.status_code == 422

        bad_title = client.post(
            "/api/v1/opportunity-discovery/rewrite-similar",
            json={"source_title": "A", "user_need": "改写一份合规的闲鱼图文草稿"},
        )
        assert bad_title.status_code == 422
