from datetime import UTC, datetime, timedelta

ENDPOINT = "/api/v1/browser-market/keyword-suggestions"


def test_keyword_suggestions_start_from_requirement_with_no_samples(client):
    result = client.post(ENDPOINT, json={
        "need": "想卖 Claude Code 的 API 接入配置", "seed": "Seedance 2.0",
    })
    assert result.status_code == 200
    data = result.json()
    assert data["topic"] == "Claude Code"
    assert data["sample_count"] == 0
    items = {row["keyword"]: row for row in data["items"]}
    assert items["Claude Code API 中转"]["kind"] == "candidate"
    assert all(row["item_count"] == 0 and not row["examples"] for row in data["items"])
    assert "Claude Code 口子" not in items


def test_keyword_suggestions_mine_recent_distinct_related_titles_and_include_evidence(client):
    assert client.post("/api/v1/models", json={
        "name": "Seedance 视频生成", "aliases": ["Seedance"], "category": "video_generation",
    }).status_code == 201
    now = datetime.now(UTC)
    rows = [
        ("101", "Seedance2.0 满血口子 图生视频 #高帧直出", "merchant_a", 10),
        ("102", "Seedance 2.0 视频按次 口子 #高帧直出", "merchant_b", 30),
        ("103", "Seedance 2.01 口子", "other_version", 50),
        ("104", "Seedance 2.0 口子 视频教程", "course_seller", 50),
        ("105", "DeepSeek 口子", "other_model", 100),
    ]

    def save(query, date, items):
        return client.post("/api/v1/browser-market/samples", json={
            "page_url": f"https://www.goofish.com/search?q={query}",
            "observed_at": date.isoformat(),
            "items": [
                {"item_id": item_id, "title": title, "seller_id": seller, "want_count": wants}
                for item_id, title, seller, wants in items
            ],
        })

    assert save("Seedance", now, rows).status_code == 200
    assert save("视频生成", now + timedelta(seconds=1), rows[:1]).status_code == 200
    assert save("旧样本", now - timedelta(days=20), [("106", "Seedance 2.0 口子", "old", 90)]).status_code == 200

    result = client.post(ENDPOINT, json={"need": "我想上架 Seedance 2.0 按次生成，不卖教程"}).json()
    assert result["topic"] == "Seedance 2.0"
    assert result["sample_count"] == 2
    suggestions = {row["keyword"]: row for row in result["items"]}
    slang = suggestions["Seedance 2.0 口子"]
    assert slang["item_count"] == slang["known_seller_count"] == 2
    assert slang["examples"][0]["url"] == "https://www.goofish.com/item?id=102"
    assert suggestions["Seedance 2.0 高帧直出"]["item_count"] == 2
    assert suggestions["Seedance 2.0 图生视频"]["item_count"] == 1
