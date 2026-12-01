"""End-to-end verification tests covering Tickets 01 through 06 and restart persistence."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.adapters.copywriter_base import DraftGenerationInput, GeneratedDraftResult
from app.config import Settings
from app.main import create_app
from app.services.draft_service import generate_listing_draft
from app.services.scheduler_service import run_scheduler_tick


def test_ticket_01_import_dedup_history_and_null_vs_zero(client: TestClient, test_settings: Settings):
    # Day 1 CSV upload with duplicate item_id across keywords, real 0, and missing nulls
    csv_path = test_settings.fixtures_dir / "sample_import.csv"
    with csv_path.open("rb") as f:
        resp = client.post(
            "/api/samples/import-csv",
            files={"file": ("sample_import.csv", f, "text/csv")},
            data={"source": "csv_import", "is_demo": "false"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_received"] == 6
    assert body["unique_items_count"] == 5
    assert body["new_observations_count"] == 5
    assert body["duplicate_skipped"] is False

    # Re-importing the exact same CSV is idempotent and adds 0 new observations
    with csv_path.open("rb") as f:
        dup_resp = client.post(
            "/api/samples/import-csv",
            files={"file": ("sample_import.csv", f, "text/csv")},
            data={"source": "csv_import", "is_demo": "false"},
        )
    assert dup_resp.status_code == 200
    assert dup_resp.json()["duplicate_skipped"] is True
    assert dup_resp.json()["new_observations_count"] == 0

    products = client.get("/api/products").json()
    by_id = {p["item_id"]: p for p in products}
    assert len(by_id) == 5

    # Same item across 2 keywords merged its matched_keywords and kept observation_count == 1
    assert set(by_id["csv-item-01"]["matched_keywords"]) == {"Claude Code", "Claude中转", "Claude接口"}
    assert by_id["csv-item-01"]["observation_count"] == 1

    # Strict 0 vs null
    assert by_id["csv-item-02"]["latest_want_count"] == 0
    assert by_id["csv-item-02"]["latest_view_count"] == 0
    assert by_id["csv-item-03"]["latest_want_count"] is None
    assert by_id["csv-item-03"]["latest_view_count"] is None

    # Day 2 JSON update for csv-item-01 adds a second history snapshot
    day2_payload = {
        "source": "json_import",
        "is_demo": False,
        "items": [
            {
                "item_id": "csv-item-01",
                "title": "Claude Code 开发者中转 API Key 按量直连",
                "url": "https://www.goofish.com/item?id=csv-item-01",
                "seller_id": "csv_seller_a",
                "seller_name": "星图接口",
                "price": 29.0,
                "want_count": 23,
                "view_count": 480,
                "observed_at": "2026-11-29T10:00:00+08:00",
                "matched_keywords": ["Claude Code"],
            }
        ],
    }
    r2 = client.post("/api/samples/import-json-body", json=day2_payload)
    assert r2.status_code == 200
    assert r2.json()["new_observations_count"] == 1

    history = client.get("/api/products/csv-item-01/history").json()
    assert len(history) == 2
    assert history[0]["want_count"] == 23
    assert history[1]["want_count"] == 15


def test_ticket_02_and_03_models_matching_and_opportunity_board(client: TestClient):
    # Load demo workspace (seeds 5 models + offline_day1.json)
    seed_resp = client.post("/api/collections/load-demo")
    assert seed_resp.status_code == 200
    assert seed_resp.json()["ok"] is True

    board = client.get("/api/opportunities").json()
    ranked = board["ranked"]
    obs_zone = board["observation_zone"]

    # Seedance (unintegrated, 2 unique sellers among 3 valid samples, avg_want=(46+32+21)/3=33.0)
    # must rank #1 ahead of integrated models, proving integration doesn't distort market rank.
    assert [r["model_name"] for r in ranked] == [
        "Seedance 视频生成",
        "Gemini 2.5 Pro",
        "Claude Code",
        "DeepSeek R1",
    ]
    assert ranked[0]["is_integrated"] is False
    assert ranked[0]["unique_seller_count"] == 2
    assert ranked[0]["valid_sample_count"] == 3
    assert ranked[0]["total_matched_count"] == 4  # xy-seedance-104 missing seller_id excluded from valid
    assert ranked[0]["missing_seller_count"] == 1
    assert ranked[0]["has_demo_data"] is True

    # Claude Code has 4 valid samples including xy-claude-204 with real want_count=0
    claude_entry = next(r for r in ranked if r["model_name"] == "Claude Code")
    assert claude_entry["unique_seller_count"] == 4
    assert claude_entry["valid_sample_count"] == 4
    assert claude_entry["total_want_count"] == 109  # 52 + 38 + 19 + 0
    assert claude_entry["avg_want_count"] == 27.25

    # Codex only has 2 valid samples in day1 -> stays in observation zone with clear reason
    assert len(obs_zone) == 1
    assert obs_zone[0]["model_name"] == "Codex 编程额度"
    assert obs_zone[0]["qualified"] is False
    assert any("有效样本不足" in reason for reason in obs_zone[0]["reasons"])

    # Verify cross-keyword dedup on Seedance samples endpoint
    seedance_id = ranked[0]["model_id"]
    samples_resp = client.get(f"/api/models/{seedance_id}/samples")
    assert samples_resp.status_code == 200
    samples_data = samples_resp.json()
    item_ids = [s["item_id"] for s in samples_data["samples"]]
    assert len(item_ids) == len(set(item_ids)) == 4
    assert "Seedance" in samples_data["insights"]["top_keywords"]

    # Broad search keyword without model name/alias in title must NOT misclassify into Seedance
    broad_import = client.post(
        "/api/samples/import-json-body",
        json={
            "source": "json_import",
            "is_demo": False,
            "items": [
                {
                    "item_id": "xy-other-video-999",
                    "title": "Runway Gen3 视频生成接口 稳定代调",
                    "url": "https://www.goofish.com/item?id=xy-other-video-999",
                    "seller_id": "seller_other_01",
                    "price": 35.0,
                    "want_count": 20,
                    "observed_at": "2026-11-29T12:00:00+08:00",
                    "matched_keywords": ["AI视频生成接口"],
                }
            ],
        },
    )
    assert broad_import.status_code == 200
    seedance_after = client.get(f"/api/models/{seedance_id}/samples").json()
    assert [s["item_id"] for s in seedance_after["samples"]] == []


def test_ticket_04_schedule_idempotency_and_failure_fallback(
    client: TestClient, test_settings: Settings
):
    client.post("/api/collections/load-demo")

    # Configure daily schedule for 09:00 Asia/Shanghai
    cfg_resp = client.put(
        "/api/collections/settings",
        json={
            "enabled": True,
            "daily_time": "09:00",
            "timezone": "Asia/Shanghai",
            "adapter_type": "offline_fixture",
            "active_fixture": "offline_day2.json",
            "stale_hours": 26,
        },
    )
    assert cfg_resp.status_code == 200
    assert cfg_resp.json()["enabled"] is True

    # Before 09:00 Asia/Shanghai (00:30 UTC == 08:30 CST) -> should not trigger
    early_utc = datetime(2026, 11, 30, 0, 30, tzinfo=timezone.utc)
    ran1, _, _ = run_scheduler_tick(test_settings.db_path, test_settings.fixtures_dir, now_utc=early_utc)
    assert ran1 is False

    # At 09:05 Asia/Shanghai (01:05 UTC == 09:05 CST) -> triggers Day 2 fixture once
    due_utc = datetime(2026, 11, 30, 1, 5, tzinfo=timezone.utc)
    ran2, res2, err2 = run_scheduler_tick(test_settings.db_path, test_settings.fixtures_dir, now_utc=due_utc)
    assert ran2 is True
    assert err2 is None
    assert res2 is not None and res2.new_observations_count == 16

    # Same day later tick -> does not re-run
    later_utc = datetime(2026, 11, 30, 2, 0, tzinfo=timezone.utc)
    ran3, _, _ = run_scheduler_tick(test_settings.db_path, test_settings.fixtures_dir, now_utc=later_utc)
    assert ran3 is False

    # Manual re-trigger of identical day2 batch -> duplicate skipped, 0 new observations
    dup_trigger = client.post(
        "/api/collections/trigger",
        json={"fixture_name": "offline_day2.json", "simulate_failure": False},
    )
    assert dup_trigger.status_code == 200
    assert dup_trigger.json()["duplicate_skipped"] is True

    # After Day 2, Codex now has 3 valid samples & >=5 wants -> moves into formal ranked board!
    board_day2 = client.get("/api/opportunities").json()
    assert any(r["model_name"] == "Codex 编程额度" for r in board_day2["ranked"])

    # Simulate failure -> latest_failed is True, yet last_success_run and ranked board are preserved
    fail_resp = client.post(
        "/api/collections/trigger",
        json={"fixture_name": "offline_day2.json", "simulate_failure": True},
    )
    assert fail_resp.status_code == 200
    assert fail_resp.json()["ok"] is False

    board_after_fail = client.get("/api/opportunities").json()
    assert board_after_fail["status"]["latest_failed"] is True
    assert "模拟采集失败" in board_after_fail["status"]["latest_failure_message"]
    assert board_after_fail["status"]["last_success_run"] is not None
    assert len(board_after_fail["ranked"]) == 5


def test_ticket_05_readiness_gate_draft_generation_and_mock_ai(
    client: TestClient, test_settings: Settings
):
    client.post("/api/collections/load-demo")
    models = {m["name"]: m for m in client.get("/api/models").json()}

    # Unintegrated model (Seedance) is blocked from draft generation
    seedance = models["Seedance 视频生成"]
    blocked_unintegrated = client.post(
        f"/api/models/{seedance['id']}/drafts/generate",
        json={"angle_hint": "高清视频"},
    )
    assert blocked_unintegrated.status_code == 422
    assert any("尚未接入" in m for m in blocked_unintegrated.json()["detail"]["missing_items"])

    # Integrated but incomplete model (DeepSeek R1) lists exact missing fields
    deepseek = models["DeepSeek R1"]
    blocked_incomplete = client.post(
        f"/api/models/{deepseek['id']}/drafts/generate",
        json={},
    )
    assert blocked_incomplete.status_code == 422
    missing = blocked_incomplete.json()["detail"]["missing_items"]
    assert "售价档位" in missing
    assert "交付方式" in missing
    assert "闲鱼类目发布权限确认" in missing

    # Integrated & ready model (Claude Code) generates draft cleanly
    claude = models["Claude Code"]
    gen_resp = client.post(
        f"/api/models/{claude['id']}/drafts/generate",
        json={"angle_hint": "Cursor与Cline专享"},
    )
    assert gen_resp.status_code == 201
    draft = gen_resp.json()
    assert draft["version_label"] == "v1"
    assert "Claude Code" in draft["title"]
    assert "体验档 ¥9.9" in draft["body"]

    # Edit draft & verify sensitive word scrubbing
    edit_resp = client.put(
        f"/api/drafts/{draft['id']}",
        json={
            "version_label": "v1-edited",
            "title": "Claude Code 稳定直连 免翻即用",
            "price_display": "9.9",
            "body": draft["body"],
            "selling_points": draft["selling_points"],
            "cover_layout_notes": draft["cover_layout_notes"],
            "status": "draft",
        },
    )
    assert edit_resp.status_code == 200
    edited = edit_resp.json()
    assert "免翻" not in edited["title"]
    assert "直连即用" in edited["title"]
    assert len(edited["compliance_warnings"]) >= 1

    # Verify pluggable CopywriterAdapter seam directly with deterministic mock AI
    class FakeAiCopywriter:
        def generate(self, payload: DraftGenerationInput) -> GeneratedDraftResult:
            assert payload.model_name == "Claude Code"
            assert "¥9.9" in payload.price_tiers
            return GeneratedDraftResult(
                title="Claude Code 开发者高并发接口 体验9.9",
                price_display="9.9",
                body=f"confirmed:{payload.delivery_method}",
                selling_points=["直连稳定", "按量透明"],
                cover_layout_notes="3行大字版式",
                generator_source="openai:mock-test",
                compliance_warnings=[],
            )

    ai_draft = generate_listing_draft(
        test_settings.db_path,
        claude["id"],
        copywriter=FakeAiCopywriter(),
    )
    assert ai_draft.generator_source == "openai:mock-test"
    assert ai_draft.version_label == "v2"


def test_ticket_06_and_restart_persistence(test_settings: Settings):
    with TestClient(create_app(test_settings)) as client:
        client.post("/api/collections/load-demo")
        models = {m["name"]: m for m in client.get("/api/models").json()}
        claude = models["Claude Code"]

        d1 = client.post(f"/api/models/{claude['id']}/drafts/generate", json={"version_label": "v1-低价引流"}).json()
        d2 = client.post(f"/api/models/{claude['id']}/drafts/generate", json={"version_label": "v2-高客单套餐"}).json()

        l1 = client.post(
            "/api/listings",
            json={
                "draft_id": d1["id"],
                "xianyu_url": "https://www.goofish.com/item?id=my-listing-01",
                "published_at": "2026-11-24",
                "status": "active",
                "notes": "主图版A",
            },
        ).json()
        l2 = client.post(
            "/api/listings",
            json={
                "draft_id": d2["id"],
                "xianyu_url": "https://www.goofish.com/item?id=my-listing-02",
                "published_at": "2026-11-24",
                "status": "active",
                "notes": "主图版B",
            },
        ).json()

        # Listing 1: Day 1 has explicit 0 valid inquiries; Day 2 has 4; Day 8 is outside 7-day window!
        client.put(
            f"/api/listings/{l1['id']}/metrics/2026-11-24",
            json={"views": 100, "wants": 3, "valid_inquiries": 0, "notes": "首日零咨询"},
        )
        client.put(
            f"/api/listings/{l1['id']}/metrics/2026-11-25",
            json={"views": 180, "wants": 6, "valid_inquiries": 4, "notes": "第二天有询盘"},
        )
        client.put(
            f"/api/listings/{l1['id']}/metrics/2026-12-01",
            json={"views": 999, "wants": 99, "valid_inquiries": 50, "notes": "第8天不应计入前7天对比"},
        )

        # Listing 2: Day 1 recorded 0 valid inquiries explicitly; Day 2 left blank (not recorded)
        client.put(
            f"/api/listings/{l2['id']}/metrics/2026-11-24",
            json={"views": 80, "wants": 2, "valid_inquiries": 0, "notes": ""},
        )

        # Listing 3: Bound to draft, zero metric rows yet -> valid_inquiries_7d must be None, NOT 0
        l3 = client.post(
            "/api/listings",
            json={
                "draft_id": d2["id"],
                "xianyu_url": "https://www.goofish.com/item?id=my-listing-03",
                "published_at": "2026-11-28",
                "status": "active",
                "notes": "刚上架未录入",
            },
        ).json()

        cmp_rows = client.get("/api/listings/compare?as_of=2026-11-30").json()
        by_lid = {row["listing"]["id"]: row for row in cmp_rows}

        assert [row["listing"]["id"] for row in cmp_rows] == [l1["id"], l2["id"], l3["id"]]
        assert by_lid[l1["id"]]["valid_inquiries_7d"] == 4
        assert by_lid[l1["id"]]["window_complete"] is True
        assert by_lid[l2["id"]]["valid_inquiries_7d"] == 0
        assert by_lid[l3["id"]]["valid_inquiries_7d"] is None

    # Simulate process restart with a brand new FastAPI app instance on the same SQLite DB
    restarted_app = create_app(
        Settings(
            db_path=Path(test_settings.db_path),
            fixtures_dir=test_settings.fixtures_dir,
            frontend_dist_dir=test_settings.frontend_dist_dir,
            enable_scheduler=False,
        )
    )
    with TestClient(restarted_app) as c2:
        assert len(c2.get("/api/opportunities").json()["ranked"]) == 4
        assert len(c2.get("/api/drafts").json()) == 2
        assert len(c2.get("/api/listings/compare?as_of=2026-11-30").json()) == 3
