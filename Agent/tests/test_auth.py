"""认证、CSRF、多用户隔离与密钥脱敏测试（Improvement.md 1.3 / 8.3）。

这些用例清除 conftest 的 dependency_overrides，走真实登录流程。
"""
from __future__ import annotations

import io
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import auth, db
from app.main import app
from app.pipeline import image_review, llm


def png(color="red", size=(32, 32)):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def anon():
    """未注入认证依赖的客户端（真实认证路径）。"""
    app.dependency_overrides.clear()
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture
def alice(anon):
    salt, digest = auth.hash_password("alice-password-1")
    user = db.create_user(username="alice", password_hash=digest, salt=salt)
    res = anon.post("/api/auth/login", json={"username": "alice", "password": "alice-password-1"})
    assert res.status_code == 200
    csrf = res.json()["csrf"]
    anon.headers.update({"X-CSRF-Token": csrf})
    yield user
    # 清理本用例创建的所有非会话用户（含 bob），避免用户名唯一约束跨用例污染
    for u in db.list_users():
        if u["username"] in ("alice", "bob"):
            db.delete_user(u["id"])


def make_bob(anon):
    salt, digest = auth.hash_password("bob-password-123")
    db.create_user(username="bob", password_hash=digest, salt=salt)
    res = _login(anon, "bob", "bob-password-123")
    anon.headers.update({"X-CSRF-Token": res.json()["csrf"]})


def _login(client, username, password):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def test_login_logout_me(anon, alice):
    me = anon.get("/api/auth/me").json()
    assert me["user"]["username"] == "alice"
    assert me["csrf"]
    assert anon.post("/api/auth/logout").status_code == 200
    assert anon.get("/api/auth/me").status_code == 401


def test_login_wrong_password_same_message(anon, alice):
    res = _login(anon, "alice", "wrong-password")
    assert res.status_code == 401
    res2 = _login(anon, "no-such-user", "wrong-password")
    assert res2.status_code == 401
    # 不泄露账号是否存在
    assert res2.json()["detail"] == res.json()["detail"]


def test_login_rate_limit(anon, alice):
    for _ in range(5):
        _login(anon, "alice", "bad-password-x")
    assert _login(anon, "alice", "bad-password-x").status_code == 429
    auth.reset_login_rate("alice", "testclient")


def test_unauthenticated_rejected(anon):
    assert anon.get("/api/scans").status_code == 401
    assert anon.get("/api/settings").status_code == 401
    assert anon.post("/api/review", json={"text": "hello"}).status_code == 401


def test_csrf_required_for_mutations(anon, alice):
    anon.headers.pop("X-CSRF-Token", None)
    res = anon.post("/api/review", json={"text": "A cotton shirt"})
    assert res.status_code == 403
    anon.headers.update({"X-CSRF-Token": "bogus"})
    assert anon.post("/api/review", json={"text": "A cotton shirt"}).status_code == 403


def test_cross_user_isolation(anon, alice):
    # alice 建任务
    res = anon.post("/api/scans/images", files=[("files", ("a.png", png(), "image/png"))])
    assert res.status_code == 201
    task_id = res.json()["id"]
    assert anon.get(f"/api/scans/{task_id}").status_code == 200

    # bob 登录后不可见、不可读、不可删（一律 404）
    make_bob(anon)
    assert all(t["id"] != task_id for t in anon.get("/api/scans").json())
    assert anon.get(f"/api/scans/{task_id}").status_code == 404
    assert anon.get(f"/api/reports/{task_id}").status_code == 404
    assert anon.delete(f"/api/scans/{task_id}").status_code == 404


def test_settings_masked_and_isolated(anon, alice):
    payload = {
        "llm": {"provider": "OpenAI", "apiKey": "sk-supersecretkey1234", "baseUrl": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
        "vision": {"provider": "OpenAI-compatible", "apiKey": "", "baseUrl": "", "model": ""},
    }
    res = anon.put("/api/settings", json=payload)
    assert res.status_code == 200
    got = anon.get("/api/settings").json()
    # 明文永不出接口
    assert "sk-supersecretkey1234" not in str(got)
    assert got["llm"]["apiKey"].startswith("****")
    # 回传脱敏值保存不清空已存密钥
    anon.put("/api/settings", json={**payload, "llm": {**payload["llm"], "apiKey": got["llm"]["apiKey"]}})
    assert db.get_settings(alice["id"])["llm"]["apiKey"] == "sk-supersecretkey1234"

    # 其它用户看不到 alice 的配置
    make_bob(anon)
    bob_settings = anon.get("/api/settings").json()
    assert "supersecret" not in str(bob_settings)


def test_settings_test_uses_stored_key_for_masked_value(anon, alice, monkeypatch):
    """回归：把 GET 返回的脱敏串回传到 /api/settings/test 时，必须回退到已存密钥。

    前端只能拿到脱敏串（****xxxx）。若把它当真实密钥去探测，就会出现
    「保存后测试正常、切走页面再回来就测不通」——本用例锁定该行为。
    """
    secret = "sk-supersecretkey1234"
    anon.put("/api/settings", json={
        "llm": {"provider": "OpenAI", "apiKey": secret, "baseUrl": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
        "vision": {"provider": "Custom", "apiKey": secret, "baseUrl": "https://vision.invalid/v1", "model": "vision"},
    })
    masked = anon.get("/api/settings").json()
    assert masked["llm"]["apiKey"].startswith("****") and masked["llm"]["apiKey"] != secret

    seen = {}
    ok = {"ok": True, "latencyMs": 1, "message": "ok"}

    def record(bucket):
        def fn(settings):
            seen[bucket] = settings
            return ok
        return fn

    monkeypatch.setattr(llm, "test_connection", record("llm"))
    monkeypatch.setattr(image_review, "test_connection", record("vision"))

    # 脱敏串回传 → 使用已存密钥
    first = anon.post("/api/settings/test", json={"kind": "llm", "apiKey": masked["llm"]["apiKey"]})
    assert first.status_code == 200, first.text
    assert first.json()["ok"] is True
    assert seen["llm"]["llm"]["apiKey"] == secret
    assert anon.post("/api/settings/test", json={"kind": "vision", "apiKey": masked["vision"]["apiKey"]}).json()["ok"] is True
    assert seen["vision"]["vision"]["apiKey"] == secret
    # 完全不传 key → 同样回退到已存密钥
    assert anon.post("/api/settings/test", json={"kind": "llm"}).json()["ok"] is True
    # 真正的新明文仍然优先生效
    assert anon.post("/api/settings/test", json={"kind": "llm", "apiKey": "sk-brand-new-key"}).json()["ok"] is True
    assert seen["llm"]["llm"]["apiKey"] == "sk-brand-new-key"


def test_bearer_token_auth_and_revoke(anon, alice):
    res = anon.post("/api/auth/tokens", json={"name": "ext"})
    assert res.status_code == 201
    token = res.json()["token"]
    assert token.startswith("igk_")
    token_id = res.json()["id"]

    # Bearer 不需要 Cookie 与 CSRF
    other = TestClient(app)
    other.headers.update({"Authorization": f"Bearer {token}"})
    assert other.get("/api/scans").status_code == 200
    assert other.post("/api/review", json={"text": "A cotton shirt"}).status_code == 200

    # 撤销后立即失效
    assert anon.delete(f"/api/auth/tokens/{token_id}").status_code == 200
    assert other.get("/api/scans").status_code == 401


def test_bearer_with_cookie_no_csrf_header(anon, alice):
    """回归：浏览器扩展场景——带 Bearer 的同时浏览器自动附带站点会话 Cookie，
    但不带 X-CSRF-Token。require_csrf 可能先于 current_user 求值，
    必须直接识别 Bearer 头豁免，而不是依赖 request.state。"""
    token = anon.post("/api/auth/tokens", json={"name": "ext"}).json()["token"]
    # anon 此时已登录（有会话 Cookie），模拟扩展请求：Bearer + Cookie、无 CSRF 头
    anon.headers.update({"Authorization": f"Bearer {token}"})
    anon.headers.pop("X-CSRF-Token", None)
    assert anon.post("/api/review", json={"text": "A cotton shirt"}).status_code == 200


def test_password_change_and_audit(anon, alice):
    res = anon.put("/api/auth/password", json={"oldPassword": "alice-password-1", "newPassword": "alice-new-pass-99"})
    assert res.status_code == 200
    res = _login(anon, "alice", "alice-new-pass-99")
    assert res.status_code == 200
    anon.headers.update({"X-CSRF-Token": res.json()["csrf"]})
    # 弱密码拒绝
    res = anon.put("/api/auth/password", json={"oldPassword": "alice-new-pass-99", "newPassword": "short"})
    assert res.status_code == 422
    # 审计已记录且不含密码
    logs = db.list_audit_logs(limit=50, action_prefix="auth.")
    assert any(l["action"] == "auth.password_changed" for l in logs)
    assert "alice-new-pass-99" not in str(logs)


def test_disabled_account_rejected(anon, alice):
    db.update_user(alice["id"], status="disabled")
    assert anon.get("/api/scans").status_code == 401
    db.update_user(alice["id"], status="active")


# ---------------- 引导创建管理员：必须显式指定密码，绝不生成随机密码 ----------------

def test_bootstrap_without_password_creates_nothing(monkeypatch):
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    before = db.count_users()
    auth.bootstrap_admin()
    assert db.count_users() == before
    assert db.get_user_by_name("admin") is None


def test_bootstrap_with_env_password(monkeypatch):
    # 库里已有 tester 会让 bootstrap 提前返回，这里模拟“库为空”的场景
    monkeypatch.setattr(db, "count_users", lambda: 0)
    monkeypatch.setenv("ADMIN_USERNAME", "bootadmin")
    monkeypatch.setenv("ADMIN_PASSWORD", "boot-pass-12345")
    try:
        auth.bootstrap_admin()
        user = db.get_user_by_name("bootadmin")
        assert user is not None and user["role"] == "admin"
        assert auth.verify_password("boot-pass-12345", user["salt"], user["password_hash"])
    finally:
        user = db.get_user_by_name("bootadmin")
        if user:
            db.delete_user(user["id"])
