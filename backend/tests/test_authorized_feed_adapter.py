import json

import httpx
import pytest
from app.adapters.authorized_feed_adapter import (
    AuthorizedFeedCollector,
    AuthorizedFeedError,
)


def test_preserves_zero_and_reports_missing_coverage():
    def reply(request):
        assert request.method == "POST"
        assert request.url.scheme == "https"
        assert json.loads(request.content) == {"keywords": ["Alpha", "Beta", "Gamma"]}
        return httpx.Response(200, json={
            "observed_at": "2026-11-01T09:00:00+08:00",
            "covered_keywords": ["alpha"],
            "failed_keywords": ["Beta"],
            "observations": [{
                "item_id": "88", "title": "Alpha", "listing_url": "https://example.com/item/88",
                "seller_id": "seller-one", "price_fen": 0, "want_count": 0, "view_count": None,
            }],
        })

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        result = AuthorizedFeedCollector(client, "https://feed.example.com/observations").collect(
            keywords=["Alpha", "Beta", "Gamma"],
        )

    assert result.samples[0].want_count == 0
    assert result.samples[0].price_fen == 0
    assert result.samples[0].view_count is None
    assert result.covered_keywords == ["Alpha"]
    assert result.failed_keywords == ["Beta", "Gamma"]
    assert result.observed_at == result.samples[0].observed_at == "2026-11-01T01:00:00+00:00"


@pytest.mark.parametrize("status, updates", [
    (302, {}), (401, {}), (200, {"observed_at": "2026-11-01"}),
    (200, {"covered_keywords": ["unexpected"]}),
    (200, {"failed_keywords": ["Alpha"]}),
    (200, {"observations": [{"item_id": "missing required values"}]}),
])
def test_invalid_responses_fail_without_upstream_details(status, updates):
    payload = {
        "observed_at": "2026-11-01T01:00:00Z",
        "covered_keywords": ["Alpha"], "failed_keywords": [], "observations": [],
        "error": "secret details",
    } | updates
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(status, json=payload))) as client:
        adapter = AuthorizedFeedCollector(client, "https://feed.example.com/observations")
        with pytest.raises(AuthorizedFeedError, match="^授权数据源请求失败或响应格式无效$"):
            adapter.capture(keywords=["Alpha"])

def test_v1_feed_capture_and_schedule_use_configured_source(test_settings, monkeypatch, caplog):
    from datetime import datetime

    from app.main import create_app
    from app.services import capture_service
    from app.services.scheduler_service import run_capture_scheduler_tick
    from fastapi.testclient import TestClient
    from pydantic import SecretStr
    from test_api_v1 import await_job

    token = "local-test-token"
    feed_url = "https://feed.example.test/observations"
    source_id = "authorized-feed"
    original_client = httpx.Client
    requests = []

    def feed(request):
        assert request.url == httpx.URL(feed_url)
        assert request.headers["Authorization"] == f"Bearer {token}"
        assert request.extensions["timeout"]["read"] == 10
        assert set(json.loads(request.content)["keywords"]) == {"Alpha", "Beta"}
        requests.append(request)
        if len(requests) == 3:
            return httpx.Response(401, json={"details": token})
        upstream_title = token if len(requests) == 4 else "Alpha"
        return httpx.Response(200, json={
            "observed_at": "2026-11-01T01:00:00Z",
            "covered_keywords": ["Alpha"], "failed_keywords": ["Beta"],
            "observations": [{
                "item_id": "mock-88", "title": upstream_title, "listing_url": "https://example.test/item/88",
                "seller_id": "seller-one", "price_fen": 2900, "want_count": 0, "view_count": None,
            }],
        })

    def mock_client(**kwargs):
        return original_client(transport=httpx.MockTransport(feed), **kwargs)

    monkeypatch.setattr(capture_service, "Client", mock_client)
    configured = test_settings.model_copy(update={
        "authorized_feed_url": feed_url, "authorized_feed_token": SecretStr(token),
    })
    request = {"source_id": source_id}
    due = datetime.fromisoformat("2026-11-01T10:00:00+00:00")

    with TestClient(create_app(configured)) as client:
        sources = client.get("/api/v1/capture-sources")
        assert sources.json()["items"][-1] == {
            "id": source_id, "dataset": "market", "available": True,
            "name": "授权市场数据", "unavailable_reason": None,
        }
        assert token not in sources.text and feed_url not in sources.text
        for name, category in (("Alpha", "llm"), ("Beta", "video_generation")):
            assert client.post("/api/v1/models", json={
                "name": name, "category": category, "monitoring_enabled": True, "keywords": [name],
            }).status_code == 201

        job = await_job(client, client.post("/api/v1/capture-runs", json=request))
        assert token not in json.dumps(job) and feed_url not in json.dumps(job)
        run = client.get("/api/v1/capture-runs").json()["items"][0]
        assert run["id"] == job["result"]["run_id"]
        assert run["status"] == "partial"
        assert run["covered_keywords"] == ["Alpha"] and run["failed_keywords"] == ["Beta"]
        observations = client.get("/api/v1/observations", params={"item_id": "mock-88"}).json()["items"]
        assert [(row["want_count"], row["view_count"]) for row in observations] == [(0, None)]

        schedule = client.put("/api/v1/capture-schedule", json={
            **request, "enabled": True, "timezone": "UTC", "local_time": "09:00",
        })
        assert schedule.status_code == 200 and schedule.json()["next_run_at"]
        scheduled = run_capture_scheduler_tick(configured.db_path, now_utc=due, settings=configured)
        assert scheduled is not None
        assert run_capture_scheduler_tick(configured.db_path, now_utc=due, settings=configured) == scheduled
        replay = httpx.Response(202, json={"job_id": scheduled})
        assert await_job(client, replay)["result"] == job["result"]
        failed = await_job(client, client.post("/api/v1/capture-runs", json=request), expected="failed")
        assert failed["error"]["code"] == "capture_source_unavailable"
        assert token not in json.dumps(failed) and feed_url not in json.dumps(failed)
        echoed = await_job(client, client.post("/api/v1/capture-runs", json=request), expected="failed")
        assert echoed["error"]["code"] == "capture_source_unavailable"
        assert token not in json.dumps(echoed)
        rows = client.get("/api/v1/observations", params={"item_id": "mock-88"}).json()["items"]
        assert len(rows) == 1 and rows[0]["title"] == "Alpha"

    invalid_settings = test_settings.model_copy(update={
        "authorized_feed_url": "http://feed.example.test/observations",
        "authorized_feed_token": SecretStr(token),
    })
    with TestClient(create_app(invalid_settings)) as client:
        assert all(row["id"] != source_id for row in client.get("/api/v1/capture-sources").json()["items"])
        assert client.post("/api/v1/capture-runs", json=request).status_code == 404
        schedule = client.get("/api/v1/capture-schedule").json()
        assert schedule["enabled"] and schedule["source_id"] == source_id
        assert schedule["next_run_at"] is None
        assert run_capture_scheduler_tick(test_settings.db_path, now_utc=due) is None
        assert client.get("/api/v1/opportunities").status_code == 200
    assert len(requests) == 4
    assert token not in caplog.text

@pytest.mark.parametrize("row", [
    {"title": "raw local-test-token"},
    {"seller_id": "local-test-token"},
    {"description": "local-test-token"},
    {"item_id": "local-test-token"},
    {"listing_url": "https://example.test/local%2Dtest%2Dtoken"},
    {"listing_url": "https://example.test:70000/item/1"},
    {"listing_url": "https://example.test\\evil.test/item/1"},
    {"cover_url": "https://example.test/a\tb"},
])
def test_rejects_secret_echo_and_invalid_product_urls(row):
    payload = {
        "observed_at": "2026-11-01T01:00:00Z",
        "covered_keywords": ["Alpha"], "failed_keywords": [],
        "observations": [{
            "item_id": "1", "title": "Alpha", "listing_url": "https://example.test/item/1",
        } | row],
    }
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload))) as client:
        adapter = AuthorizedFeedCollector(client, "https://feed.example.com/observations", token="local-test-token")
        with pytest.raises(AuthorizedFeedError, match="^授权数据源请求失败或响应格式无效$"):
            adapter.capture(keywords=["Alpha"])


@pytest.mark.parametrize("title,succeeds", [("Example", True), ("upstream%20feed", False)])
def test_short_feed_token_ignores_generated_source_but_checks_upstream_values(title, succeeds):
    payload = {
        "observed_at": "2026-11-01T01:00:00Z",
        "covered_keywords": ["Alpha"], "failed_keywords": [],
        "observations": [{"item_id": "88", "title": title, "listing_url": "https://example.test/item"}],
    }
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload))) as client:
        adapter = AuthorizedFeedCollector(client, "https://feed.example.test/observations", token="feed")
        if succeeds:
            assert adapter.capture(keywords=["Alpha"]).samples[0].source == "authorized-feed"
        else:
            with pytest.raises(AuthorizedFeedError):
                adapter.capture(keywords=["Alpha"])
