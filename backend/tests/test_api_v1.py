"""HTTP contract tests for the v1 backend."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from time import monotonic, sleep

import pytest
from app.db import get_connection
from app.main import create_app
from fastapi.testclient import TestClient


def await_job(client, response, expected="succeeded"):
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    deadline = monotonic() + 5
    while monotonic() < deadline:
        result = client.get(f"/api/v1/jobs/{job_id}")
        assert result.status_code == 200, result.text
        job = result.json()
        if job["status"] in {"succeeded", "failed"}:
            assert job["status"] == expected, job
            return job
        sleep(0.02)
    raise AssertionError(f"job did not finish: {job_id}")


def submit_import(client, stamp, content, *, dataset="demo", key=None, extension="csv", **fields):
    return client.post(
        "/api/v1/imports",
        files={"file": (f"observations.{extension}", content)},
        data={"dataset": dataset, "source_name": "pytest", "observed_at": stamp, **fields},
        headers={"Idempotency-Key": key} if key else {},
    )


def csv_sample(wants="", repeat=False):
    row = f"abc,Example,https://www.goofish.com/item?id=abc,s,2900,{wants}\n"
    return f"item_id,title,listing_url,seller_id,price_fen,want_count\n{row}{row if repeat else ''}".encode()


def test_v1_import_history_keeps_zero_and_null(client, test_settings):
    for day, wants in [(2, "0"), (1, "")]:
        stamp = f"2026-11-0{day}T01:00:00Z"
        content = csv_sample(wants, repeat=True)
        key = f"import-day-{day}"
        response = submit_import(client, stamp, content, key=key)
        assert isinstance(await_job(client, response)["result"]["run_id"], str)
        assert submit_import(client, stamp, content, key=key).json() == response.json()
    response = client.get("/api/v1/observations", params={"item_id": "abc", "dataset": "demo"})
    history = response.json()["items"]
    assert [row["want_count"] for row in history] == [0, None]
    assert all(row["price_fen"] == 2900 for row in history)
    assert all(row["listing_url"] == "https://www.goofish.com/item?id=abc" for row in history)

    equivalent_json = b'[{"item_id":"abc","title":"Example","listing_url":"https://www.goofish.com/item?id=abc","seller_id":"s","price_fen":2900,"want_count":0}]'
    job = await_job(client, submit_import(client, "2026-11-02T09:00:00+08:00", equivalent_json, extension="json"))
    assert job["result"]["run_id"] == history[0]["run_id"]
    after_reimport = client.get("/api/v1/observations", params={"item_id": "abc", "dataset": "demo"}).json()["items"]
    assert len(after_reimport) == 2
    runs = client.get("/api/v1/capture-runs", params={"dataset": "demo"}).json()["items"]
    assert [row["observed_at"] for row in runs] == ["2026-11-02T01:00:00+00:00", "2026-11-01T01:00:00+00:00"]
    assert [row["observation_count"] for row in runs] == [1, 1]
    assert [row["status"] for row in runs] == ["partial", "partial"]
    with get_connection(test_settings.db_path) as conn:
        product = conn.execute(
            "SELECT observation_count, first_observed_at, last_observed_at FROM products WHERE item_id = ?",
            ("abc",),
        ).fetchone()
    assert dict(product) == {
        "observation_count": 2,
        "first_observed_at": "2026-11-01T01:00:00+00:00",
        "last_observed_at": "2026-11-02T01:00:00+00:00",
    }


def test_v1_import_concurrent_idempotency_and_conflict(client):
    stamp = "2026-11-03T01:00:00Z"
    with ThreadPoolExecutor(max_workers=4) as executor:
        responses = list(executor.map(lambda _: submit_import(client, stamp, csv_sample(), key="same"), range(4)))
    await_job(client, responses[0])
    assert all(response.status_code == 202 and response.json() == responses[0].json() for response in responses)
    conflict = submit_import(client, stamp, csv_sample("1"), key="same")
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"


def test_v1_import_history_isolated_from_demo_and_preserves_row_times(client):
    market = await_job(client, submit_import(client, "2026-11-01T01:00:00Z", csv_sample("7"), dataset="market"))
    upload = b'[{"item_id":"abc","title":"Example","listing_url":"https://www.goofish.com/item?id=abc","price_fen":1299,"want_count":0,"description":"Reference","cover_url":"https://example.test/cover","observed_at":"2026-11-03T09:00:00+08:00","is_demo":false,"source":"ignore"}]'
    demo = await_job(client, submit_import(client, "2026-11-04T01:00:00Z", upload, extension="json"))
    demo_run = demo["result"]["run_id"]
    market_run = market["result"]["run_id"]
    assert demo_run != market_run
    market_history = client.get("/api/v1/observations", params={"item_id": "abc"}).json()["items"]
    assert [item["run_id"] for item in market_history] == [market_run]
    demo_history = client.get("/api/v1/observations", params={"run_id": demo_run}).json()["items"]
    assert len(demo_history) == 1
    item = demo_history[0]
    assert item["dataset"] == "demo"
    assert item["source_name"] == "pytest"
    assert item["observed_at"] == "2026-11-03T01:00:00+00:00"
    assert item["description"] == "Reference"
    assert item["cover_url"] == "https://example.test/cover"
    products = client.get("/api/products", params={"is_demo": False}).json()
    assert [p["latest_want_count"] for p in products] == [7]
    assert [p["observation_count"] for p in products] == [1]


def test_v1_import_validation_and_errors(client):
    invalid = submit_import(client, "2026-11-01T01:00:00", csv_sample())
    assert invalid.status_code == 422
    assert "observed_at" in invalid.json()["error"]["fields"]
    invalid_rows = await_job(
        client, submit_import(client, "2026-11-01T01:00:00Z", b'[1]', extension="json"), expected="failed"
    )
    assert invalid_rows["error"]["code"] == "invalid_import"
    bad_price = csv_sample().replace(b"2900", b"29.5")
    await_job(client, submit_import(client, "2026-11-01T01:00:00Z", bad_price), expected="failed")
    for path, status in [
        ("/api/v1/jobs/missing", 404),
        ("/api/v1/observations?run_id=999", 404),
        ("/api/v1/observations", 422),
        ("/api/v1/nonexistent", 404),
    ]:
        response = client.get(path)
        assert response.status_code == status
        assert set(response.json()["error"]) == {"code", "message", "fields"}


def test_v1_completed_job_survives_restart_and_upload_is_cleared(test_settings):
    with TestClient(create_app(test_settings)) as client:
        response = submit_import(client, "2026-11-01T01:00:00Z", csv_sample(), key="restart")
        job = await_job(client, response)
    with TestClient(create_app(test_settings)) as restarted:
        assert restarted.get(f"/api/v1/jobs/{job['id']}").json() == job
        retry = submit_import(restarted, "2026-11-01T01:00:00Z", csv_sample(), key="restart")
        assert retry.json() == response.json()
    with get_connection(test_settings.db_path) as conn:
        assert conn.execute("SELECT payload_json FROM jobs WHERE id = ?", (job["id"],)).fetchone()[0] == "{}"


def test_v1_startup_resumes_queued_import_and_marks_running_interrupted(test_settings):
    import base64

    from app.db import init_db

    init_db(test_settings.db_path)
    app = create_app(test_settings)
    queue = app.state.jobs

    def payload(stamp):
        return {
            "file_format": "csv",
            "dataset": "demo",
            "source_name": "pytest",
            "batch": {"observed_at": stamp},
            "content": base64.b64encode(csv_sample()).decode("ascii"),
        }

    running = queue.enqueue("import", payload("2026-11-01T01:00:00+00:00"), route="/api/v1/imports")
    queued = queue.enqueue("import", payload("2026-11-02T01:00:00+00:00"), route="/api/v1/imports")
    assert queue._claim().id == running

    with TestClient(create_app(test_settings)) as restarted:
        deadline = monotonic() + 5
        while monotonic() < deadline:
            response = restarted.get(f"/api/v1/jobs/{queued}")
            assert response.status_code == 200
            if response.json()["status"] == "succeeded":
                break
            sleep(0.02)
        else:
            raise AssertionError("queued job was not resumed")
        interrupted = restarted.get(f"/api/v1/jobs/{running}").json()
        assert interrupted["status"] == "failed"
        assert interrupted["error"]["code"] == "interrupted"
        runs = restarted.get("/api/v1/capture-runs", params={"dataset": "demo"}).json()["items"]
        assert [(run["status"], run["observation_count"]) for run in runs] == [
            ("partial", 1),
            ("interrupted", 0),
        ]


def test_v1_market_history_excludes_demo_flagged_rows_in_legacy_batches(client):
    response = client.post(
        "/api/samples/import-json-body",
        json={
            "source": "legacy_market",
            "is_demo": False,
            "items": [
                {"item_id": "market", "title": "Market", "url": "https://example.test/market"},
                {"item_id": "mixed", "title": "Demo", "url": "https://example.test/demo", "is_demo": True},
            ],
        },
    )
    assert response.status_code == 200, response.text
    run_id = response.json()["run"]["id"]
    market_run = client.get("/api/v1/capture-runs").json()["items"][0]
    assert market_run["id"] == str(run_id)
    history = client.get("/api/v1/observations", params={"run_id": run_id})
    assert [row["item_id"] for row in history.json()["items"]] == ["market"]
    market_item = client.get("/api/v1/observations", params={"item_id": "mixed"})
    assert market_item.json()["items"] == []
    assert market_run["observation_count"] == 1


def test_v1_observation_history_sorts_by_effective_row_timestamp(client):
    base = '{"item_id":"abc","title":"Example","listing_url":"https://example.test/abc"'
    samples = [
        ("2026-11-02T12:00:00Z", ',"observed_at":"2026-11-02T03:00:00-05:00"'),
        ("2026-11-01T12:00:00Z", ',"observed_at":"2026-11-02T17:00:00.000002+08:00"'),
        ("2026-11-01T13:00:00Z", ',"observed_at":"2026-11-02T17:00:00.000001+08:00"'),
        ("2026-11-02T08:30:00Z", ""),
    ]
    run_ids = []
    for batch_time, row_time in samples:
        content = f"[{base}{row_time}}}]".encode()
        job = await_job(client, submit_import(client, batch_time, content, extension="json"))
        run_ids.append(job["result"]["run_id"])
    history = client.get("/api/v1/observations", params={"item_id": "abc", "dataset": "demo"})
    assert [row["run_id"] for row in history.json()["items"]] == [
        run_ids[1], run_ids[2], run_ids[3], run_ids[0],
    ]


def test_v1_job_can_finish_when_failure_callback_raises(test_settings):
    from app.api_errors import ApiError
    from app.db import init_db

    def fail(job):
        raise ApiError(503, "fake_failure", "initial failure")

    def broken_callback(conn, job, error):
        conn.execute("UPDATE ai_settings SET model_name = 'callback partial write'")
        raise RuntimeError("callback failure")

    init_db(test_settings.db_path)
    app = create_app(test_settings)
    queue = app.state.jobs
    queue.register("failure-test", fail, on_failure=broken_callback)
    running = queue.enqueue("failure-test", {}, route="test")
    queued = queue.enqueue("failure-test", {}, route="test")
    assert queue._claim().id == running

    with TestClient(app) as restarted:
        assert restarted.get(f"/api/v1/jobs/{running}").json()["error"]["code"] == "interrupted"
        deadline = monotonic() + 5
        while monotonic() < deadline:
            job = restarted.get(f"/api/v1/jobs/{queued}").json()
            if job["status"] == "failed":
                assert job["error"]["code"] == "fake_failure"
                break
            sleep(0.02)
        else:
            raise AssertionError("job failed to reach a terminal state")
        with get_connection(test_settings.db_path) as conn:
            assert conn.execute("SELECT model_name FROM ai_settings").fetchone()[0] == test_settings.openai_model


def test_v1_import_supports_legacy_url_and_price_columns(client, test_settings):
    csv_bytes = (test_settings.fixtures_dir / "sample_import.csv").read_bytes()
    job = await_job(
        client,
        submit_import(client, "2026-11-28T02:00:00Z", csv_bytes, dataset="market"),
    )
    run_id = job["result"]["run_id"]
    rows = client.get("/api/v1/observations", params={"run_id": run_id, "dataset": "market"}).json()["items"]
    by_id = {row["item_id"]: row for row in rows}
    assert len(by_id) == 5
    assert by_id["csv-item-01"]["listing_url"] == "https://www.goofish.com/item?id=csv-item-01"
    assert by_id["csv-item-01"]["price_fen"] == 2900
    assert by_id["csv-item-02"]["price_fen"] == 990
    assert by_id["csv-item-02"]["want_count"] == 0
    assert by_id["csv-item-02"]["view_count"] == 0
    assert by_id["csv-item-03"]["price_fen"] == 3900
    assert by_id["csv-item-03"]["want_count"] is None
    assert by_id["csv-item-03"]["view_count"] is None

    json_payload = b'[{"item_id":"legacy-json","title":"Legacy","url":"https://www.goofish.com/item?id=legacy-json","price":19.95,"want_count":0}]'
    json_job = await_job(
        client,
        submit_import(client, "2026-11-29T02:00:00Z", json_payload, dataset="market", extension="json"),
    )
    json_rows = client.get(
        "/api/v1/observations", params={"run_id": json_job["result"]["run_id"], "dataset": "market"}
    ).json()["items"]
    assert json_rows[0]["price_fen"] == 1995
    assert json_rows[0]["listing_url"] == "https://www.goofish.com/item?id=legacy-json"

    bad_yuan = b'[{"item_id":"bad","title":"Bad","url":"https://www.goofish.com/item?id=bad","price":-5}]'
    failed_job = await_job(
        client,
        submit_import(client, "2026-11-30T02:00:00Z", bad_yuan, dataset="market", extension="json"),
        expected="failed",
    )
    assert failed_job["error"]["code"] == "invalid_import"


def test_v1_evidence_uses_model_alias_and_keeps_batch_membership(client):
    def create(name, **fields):
        response = client.post("/api/v1/models", json={
            "name": name, "category": "llm", "keywords": ["推理 API"],
            "monitoring_enabled": True, **fields,
        })
        assert response.status_code == 201, response.text
        return response.json()["id"]

    alpha = create("Alpha")
    mini = create("Alpha Mini", aliases=["AM-2"])
    suffix_only = create("Mini")
    data = (
        "item_id,title,listing_url\n"
        "one,Alpha 接口,https://www.goofish.com/item?id=one\n"
        "two,Alpha Mini 接口,https://www.goofish.com/item?id=two\n"
        "three,推理 API,https://www.goofish.com/item?id=three\n"
        "four,ＡＬＰＨＡ接口和AM-2,https://www.goofish.com/item?id=four\n"
        "five,Alphabet AM-20,https://www.goofish.com/item?id=five\n"
    ).encode()
    job = await_job(client, submit_import(client, "2026-11-01T01:00:00Z", data))
    path = f"/api/v1/opportunities/{alpha}/evidence"
    params = {"run_id": job["result"]["run_id"]}
    page = client.get(path, params={**params, "limit": 1}).json()
    assert page["items"][0]["item_id"] == "one"
    last = client.get(path, params={**params, "cursor": page["next_cursor"]}).json()
    assert [row["item_id"] for row in last["items"]] == ["four"]
    assert last["next_cursor"] is None
    exact = client.get(path, params={**params, "limit": 2}).json()
    assert [row["item_id"] for row in exact["items"]] == ["one", "four"]
    assert exact["next_cursor"] is None

    market_job = await_job(
        client,
        submit_import(
            client, "2026-11-02T01:00:00Z", data, dataset="market",
            covered_keywords='["推理 API"]', coverage_complete="true",
        ),
    )
    assert client.patch(f"/api/v1/models/{alpha}", json={"name": "Renamed"}).status_code == 200
    assert [row["item_id"] for row in client.get(path, params=params).json()["items"]] == ["one", "four"]
    default_latest = client.get(path)
    assert default_latest.status_code == 200, default_latest.text
    assert [row["item_id"] for row in default_latest.json()["items"]] == ["one", "four"]
    assert all(row["run_id"] == market_job["result"]["run_id"] for row in default_latest.json()["items"])

    other = client.get(f"/api/v1/opportunities/{mini}/evidence", params=params).json()["items"]
    assert [row["item_id"] for row in other] == ["two", "four"]
    assert client.get(f"/api/v1/opportunities/{suffix_only}/evidence", params=params).json()["items"] == []

    mismatch = client.get(path, params={**params, "dataset": "market"})
    assert mismatch.status_code == 404
    assert mismatch.json()["error"]["code"] == "capture_run_not_found"


def test_v1_model_migration_conflict_and_evidence_404s(test_settings):

    with closing(sqlite3.connect(str(test_settings.db_path))) as conn:
        conn.executescript(
            """
            CREATE TABLE monitored_models (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                category TEXT NOT NULL DEFAULT 'llm',
                aliases_json TEXT NOT NULL DEFAULT '[]',
                keywords_json TEXT NOT NULL DEFAULT '[]',
                is_integrated INTEGER NOT NULL DEFAULT 0,
                supported_features TEXT NOT NULL DEFAULT '',
                billing_unit TEXT NOT NULL DEFAULT '',
                price_tiers TEXT NOT NULL DEFAULT '',
                usage_limits TEXT NOT NULL DEFAULT '',
                delivery_method TEXT NOT NULL DEFAULT '',
                after_sales_policy TEXT NOT NULL DEFAULT '',
                category_permission_confirmed INTEGER NOT NULL DEFAULT 0,
                resale_eligibility_confirmed INTEGER NOT NULL DEFAULT 0,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            INSERT INTO monitored_models (name, category, aliases_json, keywords_json, is_integrated, created_at, updated_at)
            VALUES
                ('Legacy Connected', 'llm', '["LC"]', '["LC API"]', 1, '2026-10-01T00:00:00+00:00', '2026-10-01T00:00:00+00:00'),
                ('Legacy Watch', 'video', '[]', '["LW"]', 0, '2026-10-01T00:00:00+00:00', '2026-10-01T00:00:00+00:00');
            """
        )
        conn.commit()

    with TestClient(create_app(test_settings)) as migrated_client:
        items = migrated_client.get("/api/v1/models").json()["items"]
        assert [(m["name"], m["integration_status"], m["monitoring_enabled"], m["category"]) for m in items] == [
            ("Legacy Connected", "connected", False, "llm"),
            ("Legacy Watch", "not_connected", False, "video_generation"),
        ]
        patch_conflict = migrated_client.patch(
            f"/api/v1/models/{items[1]['id']}",
            json={"aliases": ["  ｌｃ  "]},
        )
        assert patch_conflict.status_code == 409
        assert patch_conflict.json()["error"]["code"] == "model_identity_conflict"

        empty_evidence = migrated_client.get(f"/api/v1/opportunities/{items[0]['id']}/evidence")
        assert empty_evidence.status_code == 200
        assert empty_evidence.json() == {"items": [], "next_cursor": None}

        assert migrated_client.get("/api/v1/opportunities/999/evidence").status_code == 404
        assert migrated_client.get(f"/api/v1/opportunities/{items[0]['id']}/evidence?run_id=999").status_code == 404
        assert migrated_client.get(f"/api/v1/opportunities/{items[0]['id']}/evidence?run_id=bad").status_code == 404


def test_v1_model_directory_validates_normalized_identity_and_monitoring(client):
    path = "/api/v1/models"
    request = {"name": "  Ａlpha   Model  ", "category": "video_generation", "aliases": ["Straße"]}
    result = client.post(path, json=request)
    assert result.status_code == 201, result.text
    model = result.json()
    assert isinstance(model["id"], str)
    assert model["name"] == "Alpha Model"
    assert model["category"] == "video_generation"
    assert model["monitoring_enabled"] is False
    assert model["integration_status"] == "not_connected"
    assert client.get(path).json()["items"] == [model]
    conflict = client.post(path, json={"name": "STRASSE", "category": "llm"})
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "model_identity_conflict"

    model_path = f"{path}/{model['id']}"
    expanded_name = "ﬃ" * 41
    invalid = client.post(path, json={"name": expanded_name, "category": "llm"})
    assert invalid.status_code == 422
    assert "name" in invalid.json()["error"]["fields"]
    assert client.patch(model_path, json={"name": expanded_name}).status_code == 422
    assert client.patch(model_path, json={"monitoring_enabled": True}).status_code == 422
    enabled = client.patch(model_path, json={
        "keywords": [" ＡＰＩ ", "api", "  "],
        "monitoring_enabled": True,
        "integration_status": "connected",
    }).json()
    assert enabled["keywords"] == ["API"]
    assert enabled["integration_status"] == "connected"
    assert client.patch(model_path, json={"keywords": []}).status_code == 422
    assert client.patch(model_path, json={"name": None}).status_code == 422
    assert client.get(path).json()["items"] == [enabled]
    legacy = client.get("/api/models").json()[0]
    assert legacy["is_integrated"] is True and legacy["category"] == "video"

    offer_saved = client.put(
        f"/api/models/{model['id']}",
        json={
            "name": enabled["name"],
            "category": "video",
            "aliases": enabled["aliases"],
            "keywords": enabled["keywords"],
            "is_integrated": True,
            "supported_features": "图生视频 1080p",
            "billing_unit": "按条",
            "price_tiers": "体验 ¥9.9",
            "usage_limits": "单日 20 条",
            "delivery_method": "API Key",
            "after_sales_policy": "首日包调通",
            "category_permission_confirmed": True,
            "resale_eligibility_confirmed": True,
            "notes": "渠道稳定",
        },
    )
    assert offer_saved.status_code == 200, offer_saved.text
    after_legacy = client.get(path).json()["items"][0]
    assert after_legacy["monitoring_enabled"] is True
    assert after_legacy["category"] == "video_generation"
    assert after_legacy["offer_complete"] is False

    v1_offer = client.put(
        f"{path}/{model['id']}/offer",
        json={
            "capabilities": ["图生视频 1080p"],
            "price_fen": 990,
            "billing_unit": "按条",
            "delivery_method": "API Key",
            "usage_limits": "单日 20 条",
            "after_sales": "首日包调通",
            "publication_requirements_confirmed": True,
        },
    )
    assert v1_offer.status_code == 200, v1_offer.text
    assert v1_offer.json()["offer_complete"] is True
    after_offer = client.get(path).json()["items"][0]
    assert after_offer["offer_complete"] is True


def test_v1_import_uses_enqueue_directory_and_replay_preserves_batch(test_settings):
    from app.db import init_db

    init_db(test_settings.db_path)
    app = create_app(test_settings)
    client = TestClient(app)
    model = client.post("/api/v1/models", json={
        "name": "Alpha", "category": "llm", "keywords": ["old query"], "monitoring_enabled": True,
    }).json()
    data = b"item_id,title,listing_url\none,Alpha,https://example.test/one\n"
    stamp = "2026-11-01T01:00:00Z"
    fields = {"covered_keywords": "OLD QUERY", "coverage_complete": "true"}
    queued = submit_import(client, stamp, data, key="freeze", **fields)
    assert queued.status_code == 202, queued.text
    assert client.delete(f"/api/models/{model['id']}").status_code == 409
    assert client.patch(f"/api/v1/models/{model['id']}", json={
        "name": "Beta", "keywords": ["new query"],
    }).status_code == 200

    assert app.state.jobs.process_next()
    job = await_job(client, queued)
    run_id = job["result"]["run_id"]
    assert submit_import(client, stamp, data, key="freeze", **fields).json() == queued.json()
    duplicate = submit_import(client, stamp, data, **fields)
    assert app.state.jobs.process_next()
    assert await_job(client, duplicate)["result"]["run_id"] == run_id
    evidence = f"/api/v1/opportunities/{model['id']}/evidence"
    assert [item["item_id"] for item in client.get(evidence, params={"run_id": run_id}).json()["items"]] == ["one"]
    assert client.delete(f"/api/models/{model['id']}").status_code == 409
    runs = client.get("/api/v1/capture-runs", params={"dataset": "demo"}).json()["items"]
    assert [(run["id"], run["status"], run["observation_count"]) for run in runs] == [(run_id, "succeeded", 1)]

    incomplete = submit_import(client, "2026-11-02T01:00:00Z", data, **fields)
    assert app.state.jobs.process_next()
    await_job(client, incomplete)
    runs = client.get("/api/v1/capture-runs", params={"dataset": "demo"}).json()["items"]
    assert [run["status"] for run in runs] == ["partial", "succeeded"]
    client.close()


def test_v1_ranking_is_competition_first_and_demo_is_separate(client):
    for name in ("Alpha", "Beta", "Gamma", "Delta", "Epsilon"):
        response = client.post("/api/v1/models", json={
            "name": name,
            "category": "llm",
            "keywords": [name],
            "monitoring_enabled": True,
            "integration_status": "connected" if name == "Beta" else "not_connected",
        })
        assert response.status_code == 201, response.text

    rows = [
        ("Alpha", "1", 3, 0), ("Alpha", "1", 2, 100), ("Alpha", "1", 0, 50),
        ("Beta", "2", 60, ""), ("Beta", "3", 40, ""), ("Beta", "3", 20, ""),
        ("Beta", "6", "", ""), ("Beta", "", 500, ""),
        ("Gamma", "4", 19, ""), ("Gamma", "", 80, ""),
        ("Delta", "5", 0, ""), ("Delta", "5", 0, ""), ("Delta", "5", 0, ""),
        ("Epsilon", "7", "", ""), ("Epsilon", "", 80, ""),
    ]
    csv = "item_id,title,listing_url,seller_id,want_count,price_fen\n"
    for index, (model, seller, wants, price) in enumerate(rows):
        csv += f"{index},{model},https://www.goofish.com/item?id={index},{seller},{wants},{price}\n"
    job = await_job(client, submit_import(
        client, "2026-11-02T01:00:00Z", csv.encode(),
        covered_keywords='["Alpha","Beta","Gamma","Delta","Epsilon"]', coverage_complete="true",
    ))
    response = client.get("/api/v1/opportunities", params={"dataset": "demo"})
    assert response.status_code == 200, response.text
    board = response.json()
    assert board["run"]["id"] == board["latest_attempt"]["id"] == job["result"]["run_id"]
    assert board["data_status"] == "current"
    alpha, beta = board["ranked"]
    assert [alpha["name"], beta["name"]] == ["Alpha", "Beta"]
    assert isinstance(alpha["model_id"], str)
    assert alpha["category"] == "llm"
    assert alpha["integration_status"] == "not_connected"
    assert alpha["price_range_fen"] == [0, 100]
    assert alpha["want_total"] == 5
    assert beta["valid_sample_count"] == 3
    assert beta["sample_item_count"] == 5
    assert beta["seller_count"] == 3
    assert beta["want_total"] == 120
    assert beta["mean_want_count"] == 40
    assert beta["price_range_fen"] is None
    watching = {entry["name"]: entry for entry in board["watching"]}
    assert watching["Gamma"]["reason_codes"] == ["insufficient_samples"]
    assert watching["Delta"]["reason_codes"] == ["low_demand"]
    assert watching["Delta"]["want_total"] == watching["Delta"]["mean_want_count"] == 0
    assert watching["Epsilon"]["want_total"] is None
    assert watching["Epsilon"]["mean_want_count"] is None
    market = client.get("/api/v1/opportunities").json()
    assert market["data_status"] == "empty"
    assert market["run"] is market["latest_attempt"] is None
    assert not market["ranked"]
    assert all(entry["reason_codes"] == ["no_batch"] for entry in market["watching"])


def test_v1_ranking_retains_newest_complete_evidence_after_backfills_and_failed_attempts(client):
    alpha = client.post("/api/v1/models", json={
        "name": "Alpha", "category": "video_generation", "keywords": ["Alpha"], "monitoring_enabled": True,
    }).json()
    assert client.post("/api/v1/models", json={"name": "Unmonitored", "category": "llm"}).status_code == 201
    board_path = "/api/v1/opportunities?dataset=demo"

    def submit(stamp, first_wants, *, complete=True, expected="succeeded"):
        csv = "item_id,title,listing_url,seller_id,want_count\n"
        for index, wants in enumerate((first_wants, 3, 3), start=1):
            csv += f"{index},Alpha,https://www.goofish.com/item?id={index},s1,{wants}\n"
        fields = {"covered_keywords": '["Alpha"]', "coverage_complete": "true"} if complete else {}
        return await_job(client, submit_import(client, stamp, csv.encode(), **fields), expected=expected)

    current = submit("2026-11-03T01:00:00.000002Z", 3)["result"]["run_id"]
    backfill = submit("2026-11-03T09:00:00.000001+08:00", 11)["result"]["run_id"]
    board = client.get(board_path).json()
    assert board["run"]["id"] == current
    assert board["latest_attempt"]["id"] == backfill
    assert board["data_status"] == "current"
    assert board["ranked"][0]["category"] == "video_generation"
    assert board["watching"][0]["reason_codes"] == ["no_match"]

    partial = submit("2026-11-04T01:00:00Z", 17, complete=False)["result"]["run_id"]
    board = client.get(board_path).json()
    assert board["run"]["id"] == current
    assert board["latest_attempt"]["id"] == partial
    assert board["latest_attempt"]["status"] == "partial"
    assert board["data_status"] == "stale"

    submit("2026-11-05T01:00:00Z", "invalid", expected="failed")
    board = client.get(board_path).json()
    assert board["run"]["id"] == current
    assert board["latest_attempt"]["status"] == "failed"
    assert board["data_status"] == "stale"
    assert board["ranked"][0]["want_total"] == 9

    evidence = client.get(
        f"/api/v1/opportunities/{alpha['id']}/evidence", params={"run_id": current},
    ).json()
    assert [item["want_count"] for item in evidence["items"]] == [3, 3, 3]


def test_v1_ranking_tiebreakers_reason_precedence_and_replay_counts(client):
    models = {}
    for name, status in (
        ("Alpha", "connected"),
        ("Beta", "not_connected"),
        ("Zeta", "not_connected"),
        ("aardvark", "connected"),
        ("TwoValid", "not_connected"),
        ("Seedance", "not_connected"),
    ):
        response = client.post("/api/v1/models", json={
            "name": name,
            "category": "llm",
            "keywords": [name],
            "monitoring_enabled": True,
            "integration_status": status,
        })
        assert response.status_code == 201, response.text
        models[name] = response.json()["id"]

    rows = [
        ("Alpha", "s1", 4, ""), ("Alpha", "s2", 3, ""), ("Alpha", "s2", 3, ""),
        ("Beta", "s3", 5, ""), ("Beta", "s4", 5, ""), ("Beta", "s4", 5, ""),
        ("Zeta", "s5", 2, ""), ("Zeta", "s6", 2, ""), ("Zeta", "s6", 2, ""),
        ("aardvark", "s7", 2, ""), ("aardvark", "s8", 2, ""), ("aardvark", "s8", 2, ""),
        ("TwoValid", "s9", 1, 0), ("TwoValid", "s10", 1, ""), ("TwoValid", "s11", "", ""),
    ]
    csv = "item_id,title,listing_url,seller_id,want_count,price_fen\n"
    for index, (model, seller, wants, price) in enumerate(rows, start=1):
        csv += f"m-{index},{model},https://www.goofish.com/item?id=m-{index},{seller},{wants},{price}\n"

    all_keywords = '["Alpha","Beta","Zeta","aardvark","TwoValid","Seedance"]'
    complete_job = await_job(client, submit_import(
        client, "2026-11-10T01:00:00Z", csv.encode(),
        dataset="market", covered_keywords=all_keywords, coverage_complete="true",
    ))
    pinned_run_id = complete_job["result"]["run_id"]

    board = client.get("/api/v1/opportunities", params={"dataset": "market"}).json()
    assert board["data_status"] == "current"
    assert [entry["name"] for entry in board["ranked"]] == ["Beta", "Alpha", "aardvark", "Zeta"]
    watching = {entry["name"]: entry for entry in board["watching"]}
    assert watching["TwoValid"]["sample_item_count"] == 3
    assert watching["TwoValid"]["valid_sample_count"] == 2
    assert watching["TwoValid"]["seller_count"] == 3
    assert watching["TwoValid"]["want_total"] == 2
    assert watching["TwoValid"]["price_range_fen"] == [0, 0]
    assert watching["TwoValid"]["reason_codes"] == ["insufficient_samples"]

    # Missing an enabled keyword makes coverage partial even when coverage_complete=true.
    partial_csv = b"item_id,title,listing_url,seller_id,want_count\np-1,TwoValid,https://www.goofish.com/item?id=p-1,s9,99\n"
    partial_job = await_job(client, submit_import(
        client, "2026-11-11T01:00:00Z", partial_csv,
        dataset="market", covered_keywords='["TwoValid"]', coverage_complete="true",
    ))
    stale_board = client.get("/api/v1/opportunities", params={"dataset": "market"}).json()
    assert stale_board["run"]["id"] == pinned_run_id
    assert stale_board["latest_attempt"]["id"] == partial_job["result"]["run_id"]
    assert stale_board["latest_attempt"]["status"] == "partial"
    assert stale_board["data_status"] == "stale"
    pinned_evidence = client.get(
        f"/api/v1/opportunities/{models['Alpha']}/evidence",
        params={"run_id": pinned_run_id, "dataset": "market"},
    ).json()
    assert len(pinned_evidence["items"]) == 3

    # Replaying an offline capture with matched items preserves observation_count on latest_attempt.
    await_job(client, client.post("/api/v1/capture-runs", json={"source_id": "offline-day1"}))
    await_job(client, client.post("/api/v1/capture-runs", json={"source_id": "offline-day1"}))
    demo_board = client.get("/api/v1/opportunities", params={"dataset": "demo"}).json()
    assert demo_board["run"]["id"] == demo_board["latest_attempt"]["id"]
    assert demo_board["run"]["observation_count"] == 4
    assert demo_board["latest_attempt"]["observation_count"] == 4


def test_v1_manual_capture_and_schedule_share_source(client, monkeypatch):
    def reject_network(*args, **kwargs):
        pytest.fail("offline capture opened a network connection")

    monkeypatch.setattr("socket.socket.connect", reject_network)
    source = "offline-day1"
    model = client.post("/api/v1/models", json={
        "name": "Seedance", "category": "video_generation",
        "monitoring_enabled": True, "keywords": ["Seedance"],
    })
    assert model.status_code == 201
    response = client.put("/api/v1/capture-schedule", json={
        "enabled": True, "source_id": source, "timezone": "Asia/Shanghai", "local_time": "09:00",
    })
    assert response.status_code == 200
    assert response.json()["next_run_at"] is not None
    job = await_job(client, client.post("/api/v1/capture-runs", json={"source_id": source}))
    response = client.get("/api/v1/capture-runs", params={"dataset": "demo"})
    assert response.json()["items"][0]["id"] == job["result"]["run_id"]
    assert response.json()["items"][0]["status"] == "succeeded"


def test_v1_capture_scheduler_reuses_active_job_and_keeps_last_complete(test_settings, monkeypatch):
    from datetime import UTC, datetime, timedelta
    from functools import partial

    from app.adapters.collector_base import CaptureResult
    from app.adapters.offline_adapter import (
        OfflineCollectorError,
        OfflineFixtureCollectorAdapter,
    )
    from app.services.capture_service import (
        enqueue_capture,
        prepare_capture,
        record_capture_failure,
    )
    from app.services.jobs_service import JobQueue
    from app.services.matching_service import delete_model
    from app.services.ranking_service import compute_opportunity_board_v1
    from app.services.scheduler_service import run_capture_scheduler_tick

    source = "offline-day1"
    day_one = datetime(2026, 11, 3, 1, tzinfo=UTC)
    scheduled = {
        "enabled": True, "source_id": source, "timezone": "Asia/Shanghai", "local_time": "09:00",
    }
    with TestClient(create_app(test_settings)) as client:
        assert client.get("/api/v1/capture-sources").json()["items"][0]["dataset"] == "demo"
        assert client.put("/api/v1/capture-schedule", json={**scheduled, "local_time": "29:00"}).status_code == 422
        assert client.put("/api/v1/capture-schedule", json={**scheduled, "timezone": "Mars/Olympus"}).status_code == 422
        assert client.put("/api/v1/capture-schedule", json=scheduled).status_code == 200
        model = client.post("/api/v1/models", json={
            "name": "Seedance", "category": "video_generation",
            "monitoring_enabled": True, "keywords": ["Seedance"],
        }).json()
        market_job = await_job(client, submit_import(
            client, "2026-11-02T01:00:00Z", csv_sample(), dataset="market",
            coverage_complete="true", covered_keywords='["Seedance"]',
        ))

    db = test_settings.db_path
    queue = JobQueue(db)
    queue.register("capture", partial(prepare_capture, db, test_settings.fixtures_dir), on_failure=record_capture_failure)
    assert run_capture_scheduler_tick(db, now_utc=day_one - timedelta(minutes=1)) is None
    manual = enqueue_capture(db, source_id=source, trigger="capture_manual", idempotency_key="same")
    assert run_capture_scheduler_tick(db, now_utc=day_one) == manual
    assert enqueue_capture(db, source_id=source, trigger="capture_manual", idempotency_key="reused") == manual
    assert run_capture_scheduler_tick(db, now_utc=day_one + timedelta(hours=1)) == manual
    with get_connection(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM jobs WHERE kind = 'capture'").fetchone()[0] == 1
    with pytest.raises(ValueError, match="快照"):
        delete_model(db, int(model["id"]))

    def complete(adapter, *, keywords):
        return CaptureResult(adapter.collect(keywords=keywords), keywords, [], day_one.isoformat())

    monkeypatch.setattr(OfflineFixtureCollectorAdapter, "capture", complete)
    assert queue.process_next()
    assert enqueue_capture(db, source_id=source, trigger="capture_manual", idempotency_key="reused") == manual
    good = queue.get(manual)["result"]["run_id"]
    assert compute_opportunity_board_v1(db, "demo", now_utc=day_one).data_status == "current"

    day_two = day_one + timedelta(days=1)
    demo = compute_opportunity_board_v1(db, "demo", now_utc=day_two)
    assert demo.run.id == good
    assert demo.data_status == "stale"
    market = compute_opportunity_board_v1(db, "market", now_utc=day_two)
    assert market.run.id == market_job["result"]["run_id"]
    assert market.data_status == "current"

    def partial_capture(adapter, *, keywords):
        return CaptureResult([], [], keywords, day_two.isoformat())

    monkeypatch.setattr(OfflineFixtureCollectorAdapter, "capture", partial_capture)
    partial_job = run_capture_scheduler_tick(db, now_utc=day_two)
    assert partial_job != manual
    assert queue.process_next()
    demo = compute_opportunity_board_v1(db, "demo", now_utc=day_two)
    assert demo.run.id == good
    assert demo.latest_attempt.status == "partial"
    assert demo.latest_attempt.failed_keywords == ["Seedance"]

    def fail(adapter, *, keywords):
        raise OfflineCollectorError("private adapter detail")

    monkeypatch.setattr(OfflineFixtureCollectorAdapter, "capture", fail)
    day_three = day_two + timedelta(days=1)
    failed = run_capture_scheduler_tick(db, now_utc=day_three)
    assert failed not in {manual, partial_job}
    assert queue.process_next()
    assert queue.get(failed)["error"]["code"] == "capture_source_unavailable"
    demo = compute_opportunity_board_v1(db, "demo", now_utc=day_three)
    assert demo.run.id == good
    assert demo.latest_attempt.status == "failed"
    assert demo.latest_attempt.failed_keywords == ["Seedance"]

    interrupted = enqueue_capture(db, source_id=source, trigger="capture_manual")
    assert queue._claim().id == interrupted
    with TestClient(create_app(test_settings)) as restarted:
        assert restarted.get(f"/api/v1/jobs/{interrupted}").json()["error"]["code"] == "interrupted"
        response = restarted.get("/api/v1/opportunities", params={"dataset": "demo"}).json()
        assert response["run"]["id"] == good
        assert response["latest_attempt"]["status"] == "interrupted"
        summary = restarted.get("/api/v1/capture-schedule").json()
        assert summary["latest_success_at"]
        assert summary["latest_failure_at"]

def test_v1_offline_capture_replay_keeps_observation_time(client, test_settings, monkeypatch):
    from datetime import datetime

    from app.adapters.offline_adapter import (
        OfflineCollectorError,
        OfflineFixtureCollectorAdapter,
    )
    from app.services.ranking_service import compute_opportunity_board_v1
    from app.services.scheduler_service import get_capture_schedule

    assert client.post("/api/v1/models", json={
        "name": "No matching fixture items", "category": "llm",
        "monitoring_enabled": True, "keywords": ["no match"],
    }).status_code == 201
    payload = {"source_id": "offline-day1"}
    first = await_job(client, client.post("/api/v1/capture-runs", json=payload))

    def fail(*args, **kwargs):
        raise OfflineCollectorError("fixture temporarily unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(OfflineFixtureCollectorAdapter, "capture", fail)
        await_job(client, client.post("/api/v1/capture-runs", json=payload), expected="failed")
    assert client.get("/api/v1/opportunities?dataset=demo").json()["latest_attempt"]["status"] == "failed"

    second = await_job(client, client.post("/api/v1/capture-runs", json=payload))
    assert first["id"] != second["id"]
    assert first["result"] == second["result"]
    runs = client.get("/api/v1/capture-runs", params={"dataset": "demo"}).json()["items"]
    complete_runs = [run for run in runs if run["status"] == "succeeded"]
    assert len(complete_runs) == 1
    assert complete_runs[0]["observation_count"] == 0
    assert complete_runs[0]["observed_at"] == "2026-11-29T01:00:00+00:00"

    assert client.put("/api/v1/capture-schedule", json={
        **payload, "enabled": True, "timezone": "Asia/Shanghai", "local_time": "09:00",
    }).status_code == 200
    now = datetime.fromisoformat("2026-11-30T01:10:00+00:00")
    board = compute_opportunity_board_v1(test_settings.db_path, "demo", now_utc=now)
    assert get_capture_schedule(test_settings.db_path, now_utc=now)["next_run_at"] == "2026-11-30T01:00:00+00:00"
    assert board.run.id == complete_runs[0]["id"]
    assert board.latest_attempt.status == "succeeded"
    assert board.latest_attempt.finished_at > board.run.finished_at
    assert board.data_status == "stale"

    day_two = await_job(client, client.post("/api/v1/capture-runs", json={"source_id": "offline-day2"}))
    board = compute_opportunity_board_v1(test_settings.db_path, "demo", now_utc=now)
    assert board.run.id == day_two["result"]["run_id"]
    assert board.run.observed_at == "2026-11-30T01:00:00+00:00"
    assert board.data_status == "current"

OFFER = {
    "capabilities": ["文本生成"], "price_fen": 2900, "billing_unit": "每份",
    "delivery_method": "下单后人工交付", "usage_limits": "每日 10 次",
    "after_sales": "提供连接帮助", "publication_requirements_confirmed": True,
}


def draft_model(client, status="connected"):
    model = client.post("/api/v1/models", json={
        "name": "Alpha", "category": "llm", "integration_status": status,
    }).json()
    return f"/api/v1/models/{model['id']}"


def test_v1_draft_retains_old_revision(client):
    root = draft_model(client)
    offer = client.put(f"{root}/offer", json=OFFER)
    assert offer.status_code == 200
    response = client.post(f"{root}/drafts", json={
        "offer_revision_id": offer.json()["offer_revision_id"], "angle": "新手配置",
    }, headers={"Idempotency-Key": "generate"})
    job = await_job(client, response)
    draft_id, base = job["result"]["draft_id"], job["result"]["revision_id"]
    assert client.post(f"{root}/drafts", json={
        "offer_revision_id": offer.json()["offer_revision_id"], "angle": "新手配置",
    }, headers={"Idempotency-Key": "generate"}).json() == response.json()
    path = f"/api/v1/drafts/{draft_id}"
    before = client.get(path, params={"revision_id": base}).json()
    assert "¥29.00" in before["description"]
    edited = {"base_revision_id": base, "title": "Alpha 接入说明",
              "description": "按交付方案提供连接帮助", "selling_points": ["连接帮助"]}
    headers = {"Idempotency-Key": "save"}
    saved = client.post(f"{path}/revisions", json=edited, headers=headers)
    assert saved.status_code == 201, saved.text
    assert client.post(f"{path}/revisions", json=edited, headers=headers).json() == saved.json()
    assert client.get(path, params={"revision_id": base}).json() == before
    assert client.post(f"{path}/revisions", json=edited).status_code == 409


def test_v1_draft_requires_current_complete_connected_offer(client):
    root = draft_model(client, status="not_connected")
    offer = client.put(f"{root}/offer", json=OFFER).json()
    assert client.post(f"{root}/drafts", json=offer).status_code == 409
    client.patch(root, json={"integration_status": "connected"})
    incomplete = client.put(f"{root}/offer", json={**OFFER, "billing_unit": ""}).json()
    assert client.post(f"{root}/drafts", json=offer).status_code == 409
    assert client.post(f"{root}/drafts", json=incomplete).status_code == 422


def test_v1_draft_ai_cannot_replace_offer_facts_or_use_demo_evidence(test_settings):
    from app.adapters.copywriter_base import GeneratedDraftResult

    class FixedCopywriter:
        def generate(self, payload):
            assert payload.marketing_only
            assert payload.price_tiers == "¥29.00"
            assert "9900" in payload.price_band_summary
            return GeneratedDraftResult(
                title="Alpha ¥99", price_display="¥99", body="无限额度",
                selling_points=["¥99 到手", "新手配置"], cover_layout_notes="¥99",
                generator_source="fixed",
            )

    with TestClient(create_app(test_settings, copywriter=FixedCopywriter())) as client:
        root = draft_model(client)
        offer_id = client.put(f"{root}/offer", json=OFFER).json()["offer_revision_id"]
        sample = csv_sample().replace(b"Example", b"Alpha").replace(b"2900", b"9900")
        market = await_job(client, submit_import(client, "2026-11-01T01:00:00Z", sample, dataset="market"))
        demo = await_job(client, submit_import(client, "2026-11-01T01:00:00Z", sample))
        request = {"offer_revision_id": offer_id, "evidence_run_id": demo["result"]["run_id"]}
        assert client.post(f"{root}/drafts", json=request).status_code == 404
        request["evidence_run_id"] = market["result"]["run_id"]
        job = await_job(client, client.post(f"{root}/drafts", json=request))
        revision = client.get(f"/api/v1/drafts/{job['result']['draft_id']}").json()
        assert revision["evidence_run_id"] == request["evidence_run_id"]
        assert revision["offer_revision_id"] == offer_id
        assert revision["price_display"] == "¥29.00"
        assert "¥29.00" in revision["description"] and "¥99" not in revision["description"]
        assert "¥99" not in revision["title"]
        assert revision["selling_points"] == ["新手配置"]
        assert revision["cover_layout_notes"] == ""
        assert any("¥99" in text for text in revision["compliance_warnings"])


@pytest.mark.parametrize("change", ["offer", "disconnect"])
def test_v1_draft_revalidates_after_copywriter(test_settings, change):
    from threading import Event

    from app.adapters.openai_copywriter import LocalTemplateCopywriter

    entered, proceed = Event(), Event()

    class WaitingCopywriter:
        def generate(self, payload):
            entered.set()
            assert proceed.wait(5)
            return LocalTemplateCopywriter().generate(payload)

    with TestClient(create_app(test_settings, copywriter=WaitingCopywriter())) as client:
        root = draft_model(client)
        offer_id = client.put(f"{root}/offer", json=OFFER).json()["offer_revision_id"]
        headers = {"Idempotency-Key": "first"}
        payload = {"offer_revision_id": offer_id}
        response = client.post(f"{root}/drafts", json=payload, headers=headers)
        try:
            assert response.status_code == 202 and entered.wait(5)
            if change == "offer":
                assert client.put(f"{root}/offer", json={**OFFER, "price_fen": 0}).status_code == 200
                error_code = "offer_revision_conflict"
            else:
                assert client.patch(root, json={"integration_status": "not_connected"}).status_code == 200
                error_code = "model_not_connected"
        finally:
            proceed.set()
        assert await_job(client, response, expected="failed")["error"]["code"] == error_code
        assert client.get(f"{root}/drafts").json() == {"items": []}
        assert client.post(f"{root}/drafts", json=payload, headers=headers).json() == response.json()
        assert client.post(f"{root}/drafts", json={**payload, "angle": "新手"}, headers=headers).status_code == 409


def test_v1_draft_migrates_current_legacy_copy_once(client, test_settings):
    from app.db import init_db

    root = draft_model(client)
    model_id = int(root.rsplit("/", 1)[1])
    with get_connection(test_settings.db_path) as conn:
        draft_id = conn.execute(
            """
            INSERT INTO listing_drafts (
                model_id, version_label, title, price_display, body, created_at, updated_at
            ) VALUES (?, 'legacy', '旧标题', '未知', '仅保留当前旧内容', ?, ?)
            """,
            (model_id, "2026-11-01T01:00:00Z", "2026-11-02T01:00:00Z"),
        ).lastrowid

    init_db(test_settings.db_path)
    path = f"/api/v1/drafts/{draft_id}"
    before = client.get(path).json()
    init_db(test_settings.db_path)
    assert client.get(path).json() == before
    assert before["offer_revision_id"] is None and before["evidence_run_id"] is None
    assert before["description"] == "仅保留当前旧内容"
    assert len(before["revisions"]) == 1

    response = client.put(f"/api/drafts/{draft_id}", json={
        "version_label": "legacy edited", "title": "新标题", "price_display": "未知", "body": "编辑后",
    })
    assert response.status_code == 200, response.text
    after = client.get(path).json()
    assert len(after["revisions"]) == 2
    assert after["revisions"][0] == before["revisions"][0]
    assert after["description"] == "编辑后"


def test_v1_draft_rejects_unconfirmed_delivery_and_installation(test_settings):
    from app.adapters.copywriter_base import GeneratedDraftResult

    class FixedCopywriter:
        def generate(self, payload):
            return GeneratedDraftResult(
                title="下单后自动发货", price_display="", body="",
                selling_points=["支持上门安装", "新手配置"], cover_layout_notes="",
                generator_source="fixed",
            )

    with TestClient(create_app(test_settings, copywriter=FixedCopywriter())) as client:
        root = draft_model(client)
        offer = client.put(f"{root}/offer", json=OFFER).json()
        job = await_job(client, client.post(f"{root}/drafts", json={
            "offer_revision_id": offer["offer_revision_id"], "angle": "新手配置",
        }))
        path = f"/api/v1/drafts/{job['result']['draft_id']}"
        revision = client.get(path).json()
        assert "自动发货" not in revision["title"]
        assert revision["selling_points"] == ["新手配置"]
        assert sum(any(term in warning for term in ("自动发货", "上门安装"))
                   for warning in revision["compliance_warnings"]) == 2

        edit = {"base_revision_id": revision["revision_id"], "title": "Alpha 接入说明",
                "description": "按交付方案提供连接帮助", "selling_points": ["连接帮助"]}
        for changes in ({"title": "下单后自动发货"}, {"selling_points": ["支持上门安装"]},
                        {"description": "我们可以上门安装"}, {"description": "服务包含视频生成"}):
            response = client.post(f"{path}/revisions", json={**edit, **changes})
            assert response.status_code == 422, response.text
            assert response.json()["error"]["code"] == "draft_copy_needs_changes"
        assert client.post(f"{path}/revisions", json=edit).status_code == 201


@pytest.mark.parametrize("legacy", [False, True])
def test_v1_generated_draft_can_be_saved_unchanged(test_settings, legacy):
    from app.adapters.copywriter_base import GeneratedDraftResult

    class FixedCopywriter:
        def generate(self, payload):
            return GeneratedDraftResult(
                title="Alpha 交付说明", price_display="", body="",
                selling_points=[] if legacy else ["提供连接帮助，提供在线售后"],
                cover_layout_notes="", generator_source="fixed",
            )

    with TestClient(create_app(test_settings, copywriter=FixedCopywriter())) as client:
        root = draft_model(client)
        after_sales = "提供连接帮助，提供在线售后"
        offer = client.put(f"{root}/offer", json={**OFFER, "after_sales": after_sales}).json()
        job = await_job(client, client.post(f"{root}/drafts", json={
            "offer_revision_id": offer["offer_revision_id"],
        }))
        draft_id = job["result"]["draft_id"]
        path = f"/api/v1/drafts/{draft_id}"
        before = client.get(path).json()
        assert before["title"] == "Alpha 交付说明"
        assert before["selling_points"] == ([] if legacy else [after_sales])
        copy = {"title": before["title"], "selling_points": before["selling_points"]}
        if legacy:
            response = client.put(f"/api/drafts/{draft_id}", json={
                **copy, "version_label": before["version_label"],
                "price_display": before["price_display"], "body": before["description"],
            })
            assert response.status_code == 200, response.text
        else:
            response = client.post(f"{path}/revisions", json={
                **copy, "base_revision_id": before["revision_id"], "description": before["description"],
            })
            assert response.status_code == 201, response.text
        after = client.get(path).json()
        assert after["revision_id"] != before["revision_id"]
        for field in ("title", "description", "selling_points"):
            assert after[field] == before[field]


def create_draft_revision(client):
    root = draft_model(client)
    offer = client.put(f"{root}/offer", json=OFFER)
    job = await_job(client, client.post(f"{root}/drafts", json={
        "offer_revision_id": offer.json()["offer_revision_id"],
    }))
    return job["result"]["draft_id"], job["result"]["revision_id"]


def test_v1_comparison_counts_only_first_seven_local_days(client):
    _, revision = create_draft_revision(client)
    response = client.post("/api/v1/publications", json={
        "draft_revision_id": revision, "listing_url": "https://www.goofish.com/item?id=623845",
        "published_at": "2026-11-01T23:30:00Z",
    })
    assert response.status_code == 201, response.text
    publication_id = response.json()["id"]
    for day, count in [(2, 0), (8, 4), (9, 8)]:
        response = client.put(
            f"/api/v1/publications/{publication_id}/daily-results/2026-11-0{day}",
            json={"views": None, "wants": None, "new_qualified_buyers": count},
        )
        assert response.status_code == 200, response.text
    alternate = client.post("/api/v1/publications", json={
        "draft_revision_id": revision, "listing_url": "https://www.goofish.com/item?id=623846",
        "published_at": "2026-11-03T23:30:00Z",
    }).json()["id"]
    params = [("publication_id", publication_id), ("publication_id", alternate)]
    data = client.get("/api/v1/traffic-comparison", params=params).json()
    rows = {item["publication_id"]: item for item in data["items"]}
    row = rows[publication_id]
    assert row["window_start_date"] == "2026-11-02"
    assert row["window_end_date"] == "2026-11-08"
    assert row["qualified_inquiries"] == 4
    assert row["inquiry_days_observed"] == 2
    assert rows[alternate]["window_start_date"] == "2026-11-04"
    assert rows[alternate]["qualified_inquiries"] is None


def test_v1_publication_survives_restart_with_exact_revision_and_frozen_timezone(test_settings, monkeypatch):
    from datetime import datetime, timezone

    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.services import test_metrics_service

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 2, 16, 30, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(test_metrics_service, "datetime", FixedClock)
    with TestClient(create_app(test_settings)) as client:
        draft_id, revision = create_draft_revision(client)
        draft_path = f"/api/v1/drafts/{draft_id}"
        original = client.get(draft_path, params={"revision_id": revision}).json()
        edit = client.post(f"{draft_path}/revisions", json={
            "base_revision_id": revision, "title": "Alpha 接入说明更新",
            "description": "按交付方案提供连接帮助", "selling_points": ["连接帮助"],
        })
        assert edit.status_code == 201, edit.text
        path = "/api/v1/publications"
        body = {
            "draft_revision_id": revision, "listing_url": "https://www.goofish.com/item?id=623845&utm_source=app",
            "published_at": "2026-11-02T07:30:00+08:00",
        }
        headers = {"Idempotency-Key": "register"}
        saved = client.post(path, json=body, headers=headers)
        assert saved.status_code == 201, saved.text
        publication = saved.json()
        assert publication["draft_revision_id"] == revision
        assert publication["draft_title_snapshot"] == original["title"]
        assert publication["published_at"] == "2026-11-01T23:30:00+00:00"
        assert publication["timezone"] == "Asia/Shanghai"
        assert publication["item_id"] == "623845"
        variant = {**body, "listing_url": "https://2.taobao.com/item.htm?itemId=623845"}
        assert client.post(path, json=variant).json() == publication
        assert client.post(path, json=variant, headers=headers).json()["error"]["code"] == "idempotency_conflict"
        invalid = client.post(path, json={**body, "listing_url": "https://example.test/item"}, headers=headers)
        assert invalid.status_code == 409, invalid.text
        assert invalid.json()["error"]["code"] == "idempotency_conflict"
        conflict = client.post(path, json={**variant, "draft_revision_id": edit.json()["revision_id"]})
        assert conflict.status_code == 409, conflict.text
        spoof = client.post(path, json={**body, "listing_url": "https://www.goofish.com.evil.test/item?id=623845"})
        assert spoof.status_code == 422, spoof.text
        schedule_path = "/api/v1/capture-schedule"
        schedule = client.get(schedule_path).json()
        assert client.put(schedule_path, json={**schedule, "timezone": "America/Los_Angeles"}).status_code == 200

        daily_path = f"{path}/{publication['id']}/daily-results"
        assert client.put(f"{daily_path}/2026-11-01", json={}).status_code == 422
        assert client.put(f"{daily_path}/2026-11-31", json={}).status_code == 422
        assert client.put(f"{daily_path}/2026-11-02", json={"new_qualified_buyers": True}).status_code == 422
        entries = [
            ("02", {"views": 4, "wants": 2, "new_qualified_buyers": 3}),
            ("02", {"views": 6, "wants": 2, "new_qualified_buyers": 0}),
            ("03", {"views": 9, "wants": None}),
        ]
        for day, values in entries:
            response = client.put(f"{daily_path}/2026-11-{day}", json=values)
            assert response.status_code == 200, response.text

    with TestClient(create_app(test_settings)) as restarted:
        assert restarted.post(path, json=body, headers=headers).json() == publication
        assert restarted.get(path).json() == {"items": [publication]}
        daily = restarted.get(daily_path).json()
        assert daily["published_date"] == "2026-11-02"
        assert daily["timezone"] == "Asia/Shanghai"
        assert [item["new_qualified_buyers"] for item in daily["items"]] == [0, None]
        comparison = restarted.get("/api/v1/traffic-comparison", params={"publication_id": publication["id"]}).json()
        assert comparison["items"] == [{
            "publication_id": publication["id"], "window_start_date": "2026-11-02",
            "window_end_date": "2026-11-08", "qualified_inquiries": 0, "inquiry_days_observed": 1,
            "days_elapsed": 2, "latest_views": 9, "latest_wants": 2,
        }]


def test_v1_publications_reads_limited_legacy_snapshot_without_linking_current_revision(client):
    draft_id, revision = create_draft_revision(client)
    listing = client.post("/api/listings", json={
        "draft_id": int(draft_id), "xianyu_url": "https://www.goofish.com/item?id=623845",
        "published_at": "2026-11-02",
    }).json()
    client.put(f"/api/listings/{listing['id']}/metrics/2026-11-02", json={"valid_inquiries": 0})
    edit = client.post(f"/api/v1/drafts/{draft_id}/revisions", json={
        "base_revision_id": revision, "title": "Alpha 接入说明更新",
        "description": "按交付方案提供连接帮助", "selling_points": ["连接帮助"],
    })
    assert edit.status_code == 201, edit.text
    path = "/api/v1/publications"
    legacy = client.get(path).json()["items"][0]
    assert legacy["listing_url"] == listing["xianyu_url"]
    assert legacy["draft_title_snapshot"] == listing["draft_title_snapshot"]
    assert legacy["draft_version_snapshot"] == listing["draft_version_snapshot"]
    assert legacy["published_date"] == "2026-11-02"
    assert legacy["published_at"] is None
    assert legacy["timezone"] is None
    assert legacy["draft_revision_id"] is None
    assert legacy["legacy_snapshot_limited"] is True
    assert client.get(f"{path}/{legacy['id']}/daily-results").json()["items"][0]["new_qualified_buyers"] == 0
    duplicate = client.post(path, json={
        "draft_revision_id": revision, "listing_url": "https://goofish.com/item?id=623845&from=app",
        "published_at": "2026-11-01T23:30:00Z",
    })
    assert duplicate.status_code == 409, duplicate.text


def test_v1_publication_reads_and_replaces_legacy_date_aliases(client, test_settings):
    from app.db import get_connection

    draft_id, _ = create_draft_revision(client)
    listing = client.post("/api/listings", json={
        "draft_id": int(draft_id), "xianyu_url": "https://www.goofish.com/item?id=623845",
        "published_at": "2026-11-02",
    }).json()
    with get_connection(test_settings.db_path) as conn:
        conn.executemany(
            """
            INSERT INTO test_metrics_daily (listing_id, record_date, views, valid_inquiries, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (listing["id"], "2026-11-02", 1, 1, "2026-11-04T00:00:00+00:00"),
                (listing["id"], "20261102", 6, 0, "2026-11-05T00:00:00+00:00"),
                (listing["id"], "2026-W45-1", 3, 3, "2026-11-03T00:00:00+00:00"),
                (listing["id"], "20261103", 9, 2, "2026-11-04T00:00:00+00:00"),
            ],
        )

    daily_path = f"/api/v1/publications/{listing['id']}/daily-results"
    compare = "/api/v1/traffic-comparison"
    params = {"publication_id": str(listing["id"])}
    items = client.get(daily_path).json()["items"]
    assert [(row["date"], row["views"], row["new_qualified_buyers"]) for row in items] == [
        ("2026-11-02", 6, 0), ("2026-11-03", 9, 2),
    ]
    stats = client.get(compare, params=params).json()["items"][0]
    assert (stats["qualified_inquiries"], stats["inquiry_days_observed"], stats["latest_views"]) == (2, 2, 9)
    assert client.put(f"{daily_path}/2026-11-02", json={"new_qualified_buyers": 4}).status_code == 200
    legacy_write = client.put(f"/api/listings/{listing['id']}/metrics/2026W452", json={"valid_inquiries": 0})
    assert legacy_write.status_code == 200, legacy_write.text
    assert legacy_write.json()["record_date"] == "2026-11-03"
    items = client.get(daily_path).json()["items"]
    assert [(row["date"], row["views"], row["new_qualified_buyers"]) for row in items] == [
        ("2026-11-02", None, 4), ("2026-11-03", None, 0),
    ]


def test_second_app_cannot_recover_a_live_job_and_db_reopens_after_shutdown(test_settings):
    from threading import Event

    from app.adapters.openai_copywriter import LocalTemplateCopywriter

    entered, proceed = Event(), Event()

    class WaitingCopywriter:
        def generate(self, payload):
            entered.set()
            assert proceed.wait(5)
            return LocalTemplateCopywriter().generate(payload)

    alias_path = test_settings.db_path.parent / ".." / test_settings.db_path.parent.name / test_settings.db_path.name
    same_db = test_settings.model_copy(update={"db_path": alias_path})
    with TestClient(create_app(test_settings, copywriter=WaitingCopywriter())) as client:
        root = draft_model(client)
        offer_id = client.put(f"{root}/offer", json=OFFER).json()["offer_revision_id"]
        response = client.post(f"{root}/drafts", json={"offer_revision_id": offer_id})
        try:
            assert response.status_code == 202 and entered.wait(5)
            with pytest.raises(RuntimeError, match="already in use"):
                with TestClient(create_app(same_db)):
                    pass
            job_id = response.json()["job_id"]
            assert client.get(f"/api/v1/jobs/{job_id}").json()["status"] == "running"
        finally:
            proceed.set()
        await_job(client, response)

    with TestClient(create_app(same_db)) as reopened:
        assert reopened.get(f"/api/v1/jobs/{job_id}").json()["status"] == "succeeded"


@pytest.mark.parametrize("field,invalid_url", [
    ("listing_url", "mailto:seller@example.test"),
    ("listing_url", "javascript:alert(1)"),
    ("listing_url", "https://example.test:invalid/item"),
    ("cover_url", "https://example.test:65536/cover"),
    ("cover_url", "https://example.test:/cover"),
    ("cover_url", " https://example.test/cover"),
    ("cover_url", "https://example.test/back\\slash"),
    ("cover_url", "https://user:password@example.test/cover"),
])
@pytest.mark.parametrize("legacy", [False, True])
def test_import_rejects_unsafe_listing_and_cover_urls(client, field, invalid_url, legacy):
    import json

    url_field = "url" if legacy else "listing_url"
    row = {"item_id": "invalid-url", "title": "Example", url_field: "https://example.test/item"}
    row[url_field if field == "listing_url" else field] = invalid_url
    if legacy:
        response = client.post("/api/samples/import-json-body", json={"items": [row]})
        assert response.status_code == 422
    else:
        response = submit_import(client, "2026-11-01T01:00:00Z", json.dumps([row]).encode(), extension="json")
        assert await_job(client, response, expected="failed")["error"]["code"] == "invalid_import"
    assert client.get("/api/products/invalid-url/history").json() == []
