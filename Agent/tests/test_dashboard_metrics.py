"""组件化仪表盘：布局存取/隔离、扫描趋势、流水线、模型质量、知识库、风险分布、待办与复核 API。"""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app


@pytest.fixture
def client():
    return TestClient(app)


def _make_task(owner_id: str, status: str = "completed", *, platform: str = "Amazon",
               created_ms: int | None = None, findings: list | None = None,
               stages: list | None = None, error: str | None = None) -> dict:
    now = created_ms or db.now_ms()
    task = {
        "id": db.uid("SCAN"), "type": "exact", "status": status,
        "createdAt": now, "startedAt": now,
        "finishedAt": now + 5000 if status in ("completed", "failed", "stopped") else None,
        "target": "https://example.com/item/1", "platform": platform, "keyword": None,
        "source": "url", "ownerId": owner_id,
        "currentStage": None, "progress": 100,
        "stages": stages if stages is not None else [
            {"name": "URL validation", "status": "completed", "startedAt": now, "finishedAt": now + 1000},
            {"name": "OCR processing", "status": "completed", "startedAt": now + 1000, "finishedAt": now + 2000},
        ],
        "discovery": None, "products": [], "findings": [],
        "scannedProducts": 1, "pendingProducts": 0, "failedProducts": 0,
        "completedProducts": 1, "findingsCount": len(findings or []),
    }
    if error:
        task["error"] = error
    product = {"id": db.uid("PROD"), "url": task["target"], "name": "Sample", "platform": platform,
               "status": "completed", "progress": 100, "stage": "done", "riskLevel": "high",
               "findingIds": [f["id"] for f in (findings or [])], "findingCount": len(findings or []),
               "data": {}, "ocr": []}
    task["products"] = [product["id"]]
    db.save_record(task, [product], findings or [])
    return task


def _finding(severity: str = "High", category: str = "Absolute claims") -> dict:
    return {"id": db.uid("FND"), "severity": severity, "category": category,
            "title": "使用了绝对化用语", "description": "d", "evidence": "e",
            "regulation": "广告法", "recommendation": "r", "source": "rules"}


# ---------------- 布局 ----------------

def test_layout_roundtrip_and_validation(client, test_user):
    assert client.get("/api/dashboard/layout").json() == {"layout": None}

    layout = {"widgets": [
        {"id": "stat-cards", "w": 12, "h": 1, "config": {}},
        {"id": "token-usage", "w": 8, "h": 4, "config": {"range": "7d"}},
    ]}
    res = client.put("/api/dashboard/layout", json={"layout": layout})
    assert res.status_code == 200
    got = client.get("/api/dashboard/layout").json()["layout"]
    assert got["widgets"][1]["config"]["range"] == "7d"

    assert client.put("/api/dashboard/layout", json={"layout": {"nope": 1}}).status_code == 422
    assert client.put("/api/dashboard/layout",
                      json={"layout": {"widgets": [{"id": "x", "w": "wide"}]}}).status_code == 422
    too_many = {"widgets": [{"id": f"w{i}"} for i in range(41)]}
    assert client.put("/api/dashboard/layout", json={"layout": too_many}).status_code == 422

    assert client.delete("/api/dashboard/layout").status_code == 200
    assert client.get("/api/dashboard/layout").json() == {"layout": None}


def test_layout_isolated_between_users(client, test_user):
    other = db.create_user(username="other-dash", password_hash="h", salt="s", role="user")
    try:
        client.put("/api/dashboard/layout", json={"layout": {"widgets": [{"id": "a"}]}})
        assert db.get_dashboard_layout(other["id"]) is None
        assert db.get_dashboard_layout(test_user["id"])["widgets"][0]["id"] == "a"
    finally:
        db.delete_user(other["id"])


# ---------------- 指标 ----------------

def test_scan_trends_real_data(client, test_user):
    _make_task(test_user["id"], "completed", findings=[_finding("High")])
    _make_task(test_user["id"], "failed", error="boom")
    res = client.get("/api/metrics/scan-trends?range=7d")
    assert res.status_code == 200
    body = res.json()
    assert len(body["points"]) == 7
    today = body["points"][-1]
    assert today["scans"] == 2
    assert today["completed"] == 1 and today["failed"] == 1
    assert today["successRate"] == 0.5
    assert today["findings"] == 1
    assert today["avgDurationMs"] == 5000
    # 空日期返回 0 / None，不虚报
    assert body["points"][0]["scans"] == 0
    assert body["points"][0]["successRate"] is None


def test_pipeline_stages_aggregates_real_tasks(client, test_user):
    stages = [
        {"name": "URL validation", "status": "completed", "startedAt": db.now_ms(), "finishedAt": db.now_ms() + 800},
        {"name": "OCR processing", "status": "failed", "startedAt": db.now_ms(), "finishedAt": db.now_ms() + 1600},
    ]
    _make_task(test_user["id"], "failed", stages=stages, error="ReadTimeout: https://user:pass@evil.internal/x?key=abc123")
    res = client.get("/api/metrics/pipeline-stages")
    assert res.status_code == 200
    body = res.json()
    by_name = {s["name"]: s for s in body["stages"]}
    assert by_name["OCR processing"]["failed"] == 1
    assert by_name["URL validation"]["completed"] == 1
    assert by_name["URL validation"]["avgDurationMs"] == 800
    # 错误信息已脱敏
    err = body["recentErrors"][0]
    assert "pass@" not in err["message"] and "abc123" not in err["message"]
    assert err["stage"] == "OCR processing"


def test_llm_quality_from_metering_rows(client, test_user):
    now = db.now_ms()
    db.record_token_usage("gpt-4o-mini", "text", "review", 10, 5, 15,
                          owner_id=test_user["id"], latency_ms=120, status="ok")
    db.record_token_usage("gpt-4o-mini", "text", "review", 0, 0, 0,
                          owner_id=test_user["id"], latency_ms=3000, status="error",
                          error_kind="timeout", attempts=3)
    db.record_token_usage("qwen-vl", "vision", "image", 8, 2, 10,
                          owner_id=test_user["id"], latency_ms=900, status="ok")
    res = client.get("/api/metrics/llm-quality?range=24h")
    assert res.status_code == 200
    body = res.json()
    assert body["calls"] == 3 and body["ok"] == 2 and body["errors"] == 1
    assert abs(body["successRate"] - 2 / 3) < 1e-6
    assert body["errorKinds"] == {"timeout": 1}
    assert body["retries"] == 2
    assert body["byModel"]["gpt-4o-mini"]["calls"] == 2
    assert body["byModel"]["qwen-vl"]["tokens"] == 10
    assert body["p95LatencyMs"] == 3000
    assert body["avgLatencyMs"] == (120 + 3000 + 900) / 3


def test_llm_quality_empty_shows_no_data(client):
    with db._lock:  # 清空会话内其它用例留下的计量行，验证"无数据"分支
        db._conn.execute("DELETE FROM token_usage")
        db._conn.commit()
    res = client.get("/api/metrics/llm-quality?range=24h")
    body = res.json()
    assert body["calls"] == 0
    assert body["successRate"] is None
    assert body["p95LatencyMs"] is None


def test_kb_status_reports_documents_and_freshness(client):
    res = client.get("/api/metrics/kb-status")
    assert res.status_code == 200
    body = res.json()
    assert "available" in body and "chunks" in body
    assert body["documentCount"] == len(body["documents"])


# ---------------- 风险分布 / 待办 / 复核 ----------------

def test_risk_distribution_and_review_flow(client, test_user):
    f1, f2, f3 = _finding("Critical", "IP / Trademark"), _finding("High"), _finding("Low")
    task = _make_task(test_user["id"], "completed", platform="eBay", findings=[f1, f2, f3])

    res = client.get("/api/metrics/risk-distribution")
    body = res.json()
    assert body["severity"] == {"Critical": 1, "High": 1, "Medium": 0, "Low": 1, "Info": 0}
    assert body["pendingReview"] == 2  # Critical + High 待复核
    assert body["byPlatform"]["eBay"]["Critical"] == 1

    filtered = client.get("/api/metrics/risk-distribution?platform=Amazon").json()
    assert filtered["total"] == 0

    # 复核队列：默认给出待复核项
    queue = client.get("/api/reviews").json()
    assert queue["total"] == 2
    assert queue["items"][0]["finding"]["severity"] == "Critical"

    # 提交复核结论 → 待复核数下降、历史留痕
    res = client.post(f"/api/reviews/{f1['id']}", json={
        "status": "confirmed", "conclusion": "确实存在侵权风险", "labels": ["需下架"], "note": "已通知运营",
    })
    assert res.status_code == 200
    review = res.json()["review"]
    assert review["status"] == "confirmed" and review["reviewer"] == "tester"
    assert review["history"][0]["action"] == "create"

    again = client.get("/api/metrics/risk-distribution").json()
    assert again["pendingReview"] == 1

    # 更新结论：历史追加"修改前"快照，原始 finding 不变
    client.post(f"/api/reviews/{f1['id']}", json={"status": "fixed", "note": "链接已下架"})
    review = client.get(f"/api/reviews/{f1['id']}").json()["review"]
    assert review["status"] == "fixed"
    assert review["history"][-1]["from"]["status"] == "confirmed"
    assert db.find_finding(f1["id"])["title"] == f1["title"]  # AI 原文未被覆盖

    assert client.post(f"/api/reviews/{f2['id']}", json={"status": "bogus"}).status_code == 422

    stats = client.get("/api/reviews/stats").json()
    assert stats["pending"] == 1 and stats["fixed"] == 1


def test_review_extended_statuses_and_platform_filter(client, test_user):
    """Improvement.md 3.2/3.3：补充证据/无法判断结论、重新打开、平台过滤。"""
    f = _finding("High")
    _make_task(test_user["id"], "completed", platform="Shopee", findings=[f])

    res = client.post(f"/api/reviews/{f['id']}", json={"status": "needs_evidence", "note": "需要商品原图"})
    assert res.status_code == 200
    assert client.get("/api/reviews?status=needs_evidence").json()["total"] == 1

    # 重新打开 → 回到待复核，历史留痕
    client.post(f"/api/reviews/{f['id']}", json={"status": "pending", "note": "重新打开"})
    review = client.get(f"/api/reviews/{f['id']}").json()["review"]
    assert review["status"] == "pending"
    assert review["history"][-1]["from"]["status"] == "needs_evidence"

    # 平台过滤
    assert client.get("/api/reviews?platform=Shopee").json()["total"] == 1
    assert client.get("/api/reviews?platform=Lazada").json()["total"] == 0
    # scope=all 平台过滤同样生效
    assert client.get("/api/reviews?scope=all&platform=Shopee").json()["total"] == 1
    assert client.get("/api/reviews?scope=all&platform=Lazada").json()["total"] == 0

    stats = client.get("/api/reviews/stats").json()
    assert "byStatus" in stats


def test_todos_collects_real_items(client, test_user):
    f = _finding("Critical")
    _make_task(test_user["id"], "completed", findings=[f])
    _make_task(test_user["id"], "failed", error="httpx.ReadTimeout")
    res = client.get("/api/metrics/todos")
    assert res.status_code == 200
    body = res.json()
    types = {i["type"] for i in body["items"]}
    assert "review" in types and "scan-failed" in types
    review_item = next(i for i in body["items"] if i["type"] == "review")
    assert review_item["priority"] == "high" and review_item["href"].startswith("review.html")
    failed_item = next(i for i in body["items"] if i["type"] == "scan-failed")
    assert failed_item["status"] == "failed"


def test_metrics_isolated_between_users(client, test_user):
    other = db.create_user(username="metric-other", password_hash="h", salt="s", role="user")
    try:
        _make_task(other["id"], "completed", findings=[_finding("Critical")])
        mine = client.get("/api/metrics/risk-distribution").json()
        assert mine["total"] == 0  # 只能看到当前登录用户的扫描数据
    finally:
        db.delete_user(other["id"])
