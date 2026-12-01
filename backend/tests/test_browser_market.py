from datetime import UTC, datetime, timedelta

from app.db import get_connection

SEARCH = "https://www.goofish.com/search?q=Seedance"
SELLER = "https://www.goofish.com/personal?userId=shop_a"
SAMPLES = "/api/v1/browser-market/samples"
BOARD = "/api/v1/browser-market/opportunities"


def _item(item_id, wants=None, seller="shop_a"):
    return {
        "item_id": item_id, "title": f"Seedance 视频生成 {item_id}", "seller_id": seller,
        "price_fen": 990, "want_count": wants,
    }


def _save(client, page, timestamp, *items):
    response = client.post(SAMPLES, json={"page_url": page, "observed_at": timestamp.isoformat(), "items": items})
    assert response.status_code == 200, response.text
    return response.json()


def test_browser_market_ranks_trend_and_keeps_unknowns_and_seller_scopes(client):
    now = datetime.now(UTC) - timedelta(minutes=1)
    prior = now - timedelta(hours=6)
    rows = (_item("101", 5), _item("102", 74), _item("103"), _item("104", 8), _item("105", 0))
    first = _save(client, SEARCH, prior, *rows, rows[0])
    assert first["item_count"] == 5
    assert _save(client, SEARCH, prior, *rows)["duplicate"] is True

    _save(client, SEARCH, now, _item("101", 18), _item("102", 74), _item("103"), _item("104", 2), _item("105", 0))
    _save(client, SELLER, now + timedelta(seconds=1), _item("101"), _item("201", 90), _item("666", 999, seller="other"))
    result = client.get(BOARD).json()
    assert result["items"][0]["item_id"] == "101"
    assert result["items"][0]["want_delta_24h"] == 13
    assert result["items"][1]["item_id"] == "201"
    assert result["items"][0]["want_observed_at"] != result["items"][0]["observed_at"]
    by_id = {item["item_id"]: item for item in result["items"]}
    assert by_id["104"]["want_delta_24h"] is None
    assert by_id["103"]["want_count"] is None
    assert by_id["105"]["want_count"] == 0
    assert by_id["105"]["want_delta_24h"] == 0
    assert "666" not in by_id
    assert client.get(BOARD, params={"sort": "popular"}).json()["items"][0]["item_id"] == "201"
    assert client.get(BOARD, params={"sort": "new"}).json()["items"][0]["item_id"] == "201"
    listing = client.get(BOARD, params={"source": "browser-seller:shop_a"}).json()
    assert {item["item_id"] for item in listing["items"]} == {"101", "201"}
    assert client.get("/api/v1/opportunities?dataset=market").json()["latest_attempt"] is None


def test_browser_market_validates_sources_and_preserves_frozen_model_evidence(client, test_settings):
    now = datetime.now(UTC) - timedelta(minutes=1)
    for bad_url in ("https://goofish.com.example.com/search?q=Seedance", "https://www.goofish.com/personal",
                    "https://www.goofish.com/search?q=one&q=two", "https://www.goofish.com:8443/search?q=x"):
        assert client.post(SAMPLES, json={
            "page_url": bad_url, "observed_at": now.isoformat(), "items": [_item("101", 5)],
        }).status_code == 422

    with get_connection(test_settings.db_path) as conn:
        model_id = conn.execute(
            "INSERT INTO monitored_models (name, created_at, updated_at) VALUES ('Seedance', ?, ?)",
            (now.isoformat(), now.isoformat()),
        ).lastrowid
    sample = _save(client, SEARCH, now, _item("101", 5))
    result = client.get(BOARD).json()["items"][0]
    assert result["evidence_run_id"] == sample["run_id"]
    assert result["models"] == [{"id": str(model_id), "name": "Seedance"}]

    with get_connection(test_settings.db_path) as conn:
        draft_id = conn.execute(
            """INSERT INTO listing_drafts (
                model_id, version_label, title, price_display, body, created_at, updated_at
            ) VALUES (?, 'V1', 'Own Seedance', '9.90', 'Offer', ?, ?)""",
            (model_id, now.isoformat(), now.isoformat()),
        ).lastrowid
        conn.execute(
            """INSERT INTO published_listings (
                draft_id, model_id, xianyu_url, draft_title_snapshot, draft_version_snapshot,
                published_at, created_at, updated_at
            ) VALUES (?, ?, 'https://www.goofish.com/item?id=101', 'Own Seedance', 'V1', ?, ?, ?)""",
            (draft_id, model_id, now.isoformat(), now.isoformat(), now.isoformat()),
        )
    assert not client.get(BOARD).json()["items"]
    assert _save(client, SEARCH, now, _item("101", 5))["item_count"] == 0


def test_expanded_board_preserves_other_pages_and_last_confirmed_fields(client):
    now = datetime.now(UTC) - timedelta(minutes=1)
    earlier = now - timedelta(hours=6)
    items = [_item(str(item_id), item_id) for item_id in range(101, 166)]
    items[-1]["view_count"] = 400
    assert _save(client, SEARCH, earlier, *items)["item_count"] == 65
    _save(client, SEARCH, now, {
        **_item("165"), "price_fen": None, "view_count": None,
    })

    params = {"source": "browser-search:seedance", "sort": "popular", "limit": 30}
    first = client.get(BOARD, params=params).json()
    second = client.get(BOARD, params={**params, "offset": 30}).json()
    third = client.get(BOARD, params={**params, "offset": 60}).json()
    assert first["coverage"] == {"total": 65, "priced": 65, "with_wants": 65, "with_views": 1, "with_seller": 65}
    assert [len(page["items"]) for page in (first, second, third)] == [30, 30, 5]
    assert len({item["item_id"] for page in (first, second, third) for item in page["items"]}) == 65
    latest = first["items"][0]
    assert (latest["price_fen"], latest["view_count"]) == (990, 400)
    assert latest["price_observed_at"] == latest["view_observed_at"] == earlier.isoformat()
    assert latest["observed_at"] == now.isoformat()
