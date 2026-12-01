"""TDD tests for Xianyu Draft Agent, competitor strategy recommendations, and evolving playbook."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.adapters.copywriter_base import DraftGenerationInput, GeneratedDraftResult
from app.main import create_app


OFFER = {
    "capabilities": ["生成30s"],
    "price_fen": 1000,
    "billing_unit": "一条",
    "delivery_method": "发兑换码秘钥",
    "usage_limits": "并发30",
    "after_sales": "包售后，出问题必退货",
    "publication_requirements_confirmed": True,
}


def _await_job(client: TestClient, response, expected: str = "succeeded") -> dict:
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    for _ in range(200):
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["status"] in {"succeeded", "failed"}:
            assert job["status"] == expected, job
            return job
    raise AssertionError("job timed out")


def _seed_seedance_market_data(client: TestClient) -> tuple[str, str, str]:
    model_resp = client.post(
        "/api/v1/models",
        json={
            "name": "Seedance 视频生成",
            "category": "video_generation",
            "aliases": ["Seedance", "即梦 Seedance", "Seedance 2.0", "Seedance 2.5"],
            "keywords": ["Seedance", "AI视频生成"],
            "monitoring_enabled": True,
            "integration_status": "connected",
        },
    )
    assert model_resp.status_code == 201, model_resp.text
    model_id = model_resp.json()["id"]

    offer_resp = client.put(f"/api/v1/models/{model_id}/offer", json=OFFER)
    assert offer_resp.status_code == 200, offer_resp.text
    offer_revision_id = offer_resp.json()["offer_revision_id"]

    csv_body = (
        "item_id,title,listing_url,seller_id,price_fen,want_count,view_count,description\n"
        "1087497725675,Seedance 2.5满血版低价渠道 高并发不排队 30秒视频生成,https://www.goofish.com/item?id=1087497725675,,100,120,2100,高效稳定高并发不排队适合短视频创作者\n"
        "1051653148477,秒发Seedance 2.0无限 纯技术独享 AI视频生成无套路 不排队,https://www.goofish.com/item?id=1051653148477,seller-top,100,722,8859,多任务并行跑适合漫剧分镜与视频创作\n"
        "1092560162198,Seedance 2.5体验指南 新一代AI视频模型 短视频创作分镜,https://www.goofish.com/item?id=1092560162198,seller-2,1990,85,1500,适合短视频剪辑和AI影视创作\n"
    ).encode("utf-8")
    imp = client.post(
        "/api/v1/imports",
        files={"file": ("seedance.csv", csv_body, "text/csv")},
        data={
            "dataset": "market",
            "source_name": "browser-search:seedance",
            "observed_at": "2026-12-01T10:00:00Z",
            "covered_keywords": "Seedance,AI视频生成",
            "coverage_complete": "true",
        },
    )
    run_id = _await_job(client, imp)["result"]["run_id"]
    return model_id, offer_revision_id, run_id


def test_strategy_recommendations_mine_competitor_keywords_and_directions(test_settings):
    with TestClient(create_app(test_settings)) as client:
        model_id, _, run_id = _seed_seedance_market_data(client)

        resp = client.post(
            f"/api/v1/models/{model_id}/strategy-recommendations",
            json={"use_ai": False},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()

        assert data["evidence_run_id"] == run_id
        assert data["sample_count"] == 3
        assert len(data["hot_keywords"]) >= 2
        # Top viral competitor (722 wants) must appear first
        assert data["top_competitors"][0]["item_id"] == "1051653148477"
        assert data["top_competitors"][0]["want_count"] == 722
        # Must provide actionable Xianyu traffic directions with keywords & angle
        assert len(data["traffic_directions"]) >= 3
        first_dir = data["traffic_directions"][0]
        assert first_dir["name"]
        assert first_dir["angle"]
        assert first_dir["recommended_keywords"]
        assert first_dir["title_example"]
        assert first_dir["rationale"]
        assert first_dir["cta_tip"]
        # Blacklisted spam/sensitive terms must never be recommended
        all_kw = {k["term"] for k in data["hot_keywords"]}
        assert not (all_kw & {"秒发", "微信", "vx", "翻墙", "代充"})


def test_playbook_crud_and_evolution_feed_into_draft_agent(test_settings):
    captured_inputs: list[DraftGenerationInput] = []

    class CapturingXianyuAgent:
        def generate(self, payload: DraftGenerationInput) -> GeneratedDraftResult:
            captured_inputs.append(payload)
            return GeneratedDraftResult(
                title="Seedance 2.0 即梦AI视频生成 并发30兑换码",
                price_display="¥10.00",
                body=(
                    "短视频创作者、漫剧分镜、电商视觉素材看过来，告别低效折腾。\n"
                    "围绕生成30s与并发30场景清晰交付，拍前欢迎私聊沟通需求。"
                ),
                selling_points=[
                    "Seedance 2.0 热门短视频分镜场景",
                    "生成30s",
                    "并发30",
                    "发兑换码秘钥",
                    "包售后，出问题必退货",
                ],
                cover_layout_notes="第1行：Seedance 视频生成\n第2行：发兑换码秘钥 · 并发30\n第3行：短视频/分镜创作拍前沟通",
                generator_source="agent:test-xianyu",
            )

    with TestClient(create_app(test_settings, copywriter=CapturingXianyuAgent())) as client:
        model_id, offer_rev_id, run_id = _seed_seedance_market_data(client)

        # 1. Add manual operational playbook rule
        add_resp = client.post(
            f"/api/v1/models/{model_id}/playbook",
            json={
                "rule_type": "title_formula",
                "content": "标题前12字优先放 Seedance 2.0 + 即梦 + AI视频生成 核心搜索词",
            },
        )
        assert add_resp.status_code == 201, add_resp.text
        rule_id = add_resp.json()["id"]

        # 2. Generate draft referencing market evidence -> agent receives competitor signals & playbook!
        gen_resp = client.post(
            f"/api/v1/models/{model_id}/drafts",
            json={
                "offer_revision_id": offer_rev_id,
                "evidence_run_id": run_id,
                "angle": "高并发短视频创作",
            },
        )
        job = _await_job(client, gen_resp)
        draft_id = job["result"]["draft_id"]
        revision_id = job["result"]["revision_id"]

        assert len(captured_inputs) == 1
        agent_input = captured_inputs[0]
        assert agent_input.top_keywords, "Draft agent should receive mined competitor keywords"
        assert agent_input.competitor_titles, "Draft agent should receive top competitor titles"
        assert any("前12字" in r for r in agent_input.playbook_rules)

        # 3. Draft keeps real Xianyu title, marketing body above locked delivery facts, and cover notes!
        draft = client.get(f"/api/v1/drafts/{draft_id}").json()
        assert draft["title"] == "Seedance 2.0 即梦AI视频生成 并发30兑换码"
        assert "短视频创作者" in draft["description"]
        assert "售价：¥10.00（一条）" in draft["description"]
        assert "发兑换码秘钥" in draft["description"]
        assert "第1行：Seedance 视频生成" in draft["cover_layout_notes"]
        assert "Seedance 2.0 热门短视频分镜场景" in draft["selling_points"]

        # Generated draft MUST be savable unchanged through revision editor
        save_resp = client.post(
            f"/api/v1/drafts/{draft_id}/revisions",
            json={
                "base_revision_id": revision_id,
                "title": draft["title"],
                "description": draft["description"],
                "selling_points": draft["selling_points"],
            },
        )
        assert save_resp.status_code == 201, save_resp.text

        # 4. Publish and record strong 7-day trial metrics -> evolve playbook learns from real results!
        pub_resp = client.post(
            "/api/v1/publications",
            json={
                "draft_revision_id": revision_id,
                "listing_url": "https://www.goofish.com/item?id=9988776655",
                "published_at": "2026-12-01T02:00:00Z",
            },
        )
        assert pub_resp.status_code == 201, pub_resp.text
        pub_id = pub_resp.json()["id"]

        daily_resp = client.put(
            f"/api/v1/publications/{pub_id}/daily-results/2026-12-01",
            json={"views": 650, "wants": 42, "new_qualified_buyers": 9},
        )
        assert daily_resp.status_code == 200, daily_resp.text

        # Evolve agent playbook from competitor data + winning 7d trial metrics
        evolve_resp = client.post(
            f"/api/v1/models/{model_id}/playbook/evolve",
            json={"evidence_run_id": run_id, "use_ai": False},
        )
        assert evolve_resp.status_code == 200, evolve_resp.text
        evolved = evolve_resp.json()
        assert len(evolved["added_rules"]) >= 1
        assert any(
            "有效咨询" in r["content"] or "Seedance" in r["content"]
            for r in evolved["rules"]
        )

        # Next draft generation automatically sees winning trial patterns!
        gen2 = client.post(
            f"/api/v1/models/{model_id}/drafts",
            json={"offer_revision_id": offer_rev_id, "evidence_run_id": run_id},
        )
        _await_job(client, gen2)
        assert len(captured_inputs) == 2
        assert captured_inputs[1].trial_winners, "Agent should receive past winning trial patterns"

        # Delete manual rule works cleanly
        del_resp = client.delete(f"/api/v1/models/{model_id}/playbook/{rule_id}")
        assert del_resp.status_code == 200
        assert del_resp.json() == {"deleted": True}


def test_local_template_copywriter_produces_xianyu_style_marketing_copy():
    from app.adapters.openai_copywriter import LocalTemplateCopywriter

    payload = DraftGenerationInput(
        model_name="Seedance 视频生成",
        model_aliases=["Seedance 2.0", "即梦"],
        category="video_generation",
        supported_features="生成30s",
        billing_unit="一条",
        price_tiers="¥10.00",
        usage_limits="并发30",
        delivery_method="发兑换码秘钥",
        after_sales_policy="包售后，出问题必退货",
        top_keywords=["Seedance 2.5", "短视频", "漫剧分镜", "高并发"],
        competitor_titles=["Seedance 2.5满血版 高并发不排队 短视频创作"],
        angle_hint="高并发短视频创作",
        marketing_only=True,
        allowed_titles=("Seedance 视频生成 接入说明",),
        allowed_selling_points=("生成30s", "并发30", "发兑换码秘钥", "包售后，出问题必退货"),
    )
    result = LocalTemplateCopywriter().generate(payload)
    assert result.title != "Seedance 视频生成 接入说明"
    assert len(result.title) <= 30
    assert "Seedance" in result.title
    assert result.body.strip() != ""
    assert result.cover_layout_notes.strip() != ""
    assert len(result.selling_points) >= 3
