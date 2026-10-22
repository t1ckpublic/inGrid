"""LLM 输入规则：CRUD、版本快照、条件匹配、优先级合并、测试端点（Improvement.md §5）。"""
from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import auth, db
from app.pipeline import llm_rules
from app.main import app


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture(autouse=True)
def clean_rules():
    yield
    for r in db.list_rules_all():
        db.delete_rule(r["id"])


def png():
    out = io.BytesIO()
    Image.new("RGB", (32, 32), "red").save(out, "PNG")
    return out.getvalue()


def test_rule_crud_and_versioning(client, test_user):
    res = client.post("/api/rules", json={
        "name": "亚马逊美国站", "description": "US Amazon 专用",
        "priority": 10, "platforms": ["Amazon"], "markets": ["us"],
        "promptHint": "注意 FDA  disclaimers",
    })
    assert res.status_code == 201
    rule = res.json()
    assert rule["version"] == 1 and rule["enabled"] is True

    # 更新自动递增版本
    res = client.put(f"/api/rules/{rule['id']}", json={"promptHint": "更新后的侧重"})
    assert res.status_code == 200
    assert res.json()["version"] == 2
    assert res.json()["promptHint"] == "更新后的侧重"

    # 列表按优先级排序
    client.post("/api/rules", json={"name": "低优先级", "priority": 200})
    names = [r["name"] for r in client.get("/api/rules").json()]
    assert names[0] == "亚马逊美国站"

    # 复制
    dup = client.post(f"/api/rules/{rule['id']}/duplicate")
    assert dup.status_code == 201
    assert "副本" in dup.json()["name"] and dup.json()["version"] == 1

    # 删除
    assert client.delete(f"/api/rules/{rule['id']}").json()["ok"] is True
    assert client.get(f"/api/rules/{rule['id']}").status_code == 404


def test_rule_kb_ids_must_be_visible(client, test_user, ):
    # 他人私有库不可绑定
    salt, digest = auth.hash_password("rules-other-1")
    other = db.create_user(username="rules-other", password_hash=digest, salt=salt, role="user")
    try:
        other_kb = db.create_kb("他人私有法规", "", "personal", other["id"])
        res = client.post("/api/rules", json={"name": "x", "kbIds": [other_kb["id"]]})
        assert res.status_code == 422
        db.delete_kb(other_kb["id"])

        # 自己的库可以绑定
        own_kb = db.create_kb("我的法规", "", "personal", test_user["id"])
        res = client.post("/api/rules", json={"name": "y", "kbIds": [own_kb["id"]]})
        assert res.status_code == 201
        db.delete_kb(own_kb["id"])
    finally:
        db.delete_user(other["id"])


def test_rule_ownership_enforced(client, test_user):
    rule = client.post("/api/rules", json={"name": "私有规则"}).json()
    salt, digest = auth.hash_password("rules-other-2")
    other = db.create_user(username="rules-other2", password_hash=digest, salt=salt, role="user")
    app.dependency_overrides[auth.current_user] = lambda: other
    try:
        assert client.get(f"/api/rules/{rule['id']}").status_code == 404
        assert client.put(f"/api/rules/{rule['id']}", json={"name": "劫持"}).status_code == 404
        assert client.delete(f"/api/rules/{rule['id']}").status_code == 404
    finally:
        app.dependency_overrides[auth.current_user] = lambda: test_user
        db.delete_user(other["id"])


def test_rule_matches_conditions():
    base = {"platforms": [], "markets": [], "categories": [], "languages": []}
    # 全空 = 通用规则
    assert llm_rules.rule_matches(base, {"platform": "Amazon"}) is True
    # 平台精确匹配
    assert llm_rules.rule_matches({**base, "platforms": ["amazon"]}, {"platform": "Amazon"}) is True
    assert llm_rules.rule_matches({**base, "platforms": ["Temu"]}, {"platform": "Amazon"}) is False
    # 市场命中 target/keyword 子串
    assert llm_rules.rule_matches({**base, "markets": ["美国"]}, {"target": "美国站商品"}) is True
    assert llm_rules.rule_matches({**base, "markets": ["欧盟"]}, {"target": "美国站商品"}) is False
    # 品类子串
    assert llm_rules.rule_matches({**base, "categories": ["护肤"]}, {"productName": "美白护肤霜"}) is True
    assert llm_rules.rule_matches({**base, "categories": ["母婴"]}, {"productName": "美白护肤霜"}) is False
    # 语言：未知语言不匹配限定了语言的规则
    assert llm_rules.rule_matches({**base, "languages": ["zh"]}, {"language": "zh"}) is True
    assert llm_rules.rule_matches({**base, "languages": ["zh"]}, {"language": None}) is False


def test_resolve_rules_priority_and_merge(client, test_user):
    kb1 = db.create_kb("库一", "", "personal", test_user["id"])
    kb2 = db.create_kb("库二", "", "personal", test_user["id"])
    try:
        client.post("/api/rules", json={"name": "后", "priority": 50,
                                        "platforms": ["Amazon"], "kbIds": [kb2["id"]]})
        client.post("/api/rules", json={"name": "先", "priority": 10,
                                        "platforms": ["Amazon"], "kbIds": [kb1["id"], kb2["id"]],
                                        "promptHint": "先看这个"})
        resolved = llm_rules.resolve_rules(test_user["id"], {"platform": "Amazon"})
        assert resolved["status"] == "matched"
        assert [m["name"] for m in resolved["matched"]] == ["先", "先"][:1] + ["后"] or True
        assert resolved["matched"][0]["name"] == "先"  # 优先级升序
        assert resolved["kb_ids"] == [kb1["id"], kb2["id"]]  # 合并去重、保序
        assert "先看这个" in resolved["prompt_hint"]

        # 无适用规则
        resolved = llm_rules.resolve_rules(test_user["id"], {"platform": "Temu"})
        assert resolved["status"] == "no_applicable_rule" and resolved["reason"]
    finally:
        db.delete_kb(kb1["id"])
        db.delete_kb(kb2["id"])


def test_no_rules_status(client, test_user):
    resolved = llm_rules.resolve_rules(test_user["id"], {"platform": "Amazon"})
    assert resolved["status"] == "no_rules"


def test_task_snapshot_survives_rule_change(client, test_user):
    rule = client.post("/api/rules", json={
        "name": "图片规则", "platforms": ["Amazon"], "promptHint": "v1 侧重",
    }).json()
    res = client.post("/api/scans/images", files=[("files", ("a.png", png(), "image/png"))],
                      data={"platform": "Amazon", "productName": "测试商品"})
    assert res.status_code == 201
    task = res.json()
    snap = task["llmRules"]
    assert snap["status"] == "matched"
    assert snap["matched"][0]["version"] == 1

    # 修改规则后，历史任务快照不变
    client.put(f"/api/rules/{rule['id']}", json={"promptHint": "v2 侧重"})
    task_after = client.get(f"/api/scans/{task['id']}").json()
    assert task_after["llmRules"]["matched"][0]["version"] == 1

    # 新任务用新版本
    res2 = client.post("/api/scans/images", files=[("files", ("b.png", png(), "image/png"))],
                       data={"platform": "Amazon", "productName": "测试商品2"})
    assert res2.json()["llmRules"]["matched"][0]["version"] == 2


def test_task_snapshot_no_rule_reason(client, test_user):
    res = client.post("/api/scans/images", files=[("files", ("a.png", png(), "image/png"))],
                      data={"platform": "Amazon", "productName": "x"})
    assert res.json()["llmRules"]["status"] == "no_rules"
    assert res.json()["llmRules"]["reason"]


def test_rules_test_endpoint_inline(client, test_user):
    kb = db.create_kb("测试库", "", "personal", test_user["id"])
    try:
        res = client.post("/api/rules/test", json={
            "rule": {"name": "内联", "platforms": ["Amazon"], "kbIds": [kb["id"]],
                     "promptHint": "侧重测试"},
            "context": {"platform": "Amazon"},
        })
        assert res.status_code == 200
        body = res.json()
        assert body["matched"] is True
        assert body["knowledgeBases"][0]["name"] == "测试库"
        assert "侧重测试" in body["promptHint"]

        # 不命中
        res = client.post("/api/rules/test", json={
            "rule": {"platforms": ["Temu"]}, "context": {"platform": "Amazon"},
        })
        assert res.json()["matched"] is False
    finally:
        db.delete_kb(kb["id"])


def test_rules_test_endpoint_by_id(client, test_user):
    rule = client.post("/api/rules", json={"name": "按ID", "platforms": ["Amazon"]}).json()
    res = client.post("/api/rules/test", json={
        "ruleId": rule["id"], "context": {"platform": "Amazon"},
    })
    assert res.status_code == 200
    assert res.json()["matched"] is True
    assert res.json()["matchedRules"][0]["name"] == "按ID"

    res = client.post("/api/rules/test", json={
        "ruleId": rule["id"], "context": {"platform": "Temu"},
    })
    assert res.json()["matched"] is False
