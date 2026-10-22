"""管理后台 API：权限、用户管理、审计（Improvement.md 1.4）。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import auth, db
from app.main import app


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def plain_user():
    salt, digest = auth.hash_password("plain-password-1")
    user = db.create_user(username="plain", password_hash=digest, salt=salt, role="user")
    yield user
    if db.get_user(user["id"]):
        db.delete_user(user["id"])


def _as_plain_user(user):
    app.dependency_overrides[auth.current_user] = lambda: user


def test_admin_routes_reject_non_admin(client, plain_user):
    _as_plain_user(plain_user)
    for path in ("/api/admin/users", "/api/admin/audit", "/api/admin/overview"):
        res = client.get(path)
        assert res.status_code == 403, path


def test_list_users_never_leaks_credentials(client, test_user):
    res = client.get("/api/admin/users")
    assert res.status_code == 200
    users = res.json()
    assert any(u["username"] == "tester" for u in users)
    for u in users:
        assert "password_hash" not in u
        assert "salt" not in u
        assert set(u) == {"id", "username", "role", "status", "createdAt", "lastLoginAt", "taskCount"}


def test_create_update_reset_delete_user_flow(client):
    res = client.post("/api/admin/users", json={"username": "op1", "password": "op-password-1", "role": "user"})
    assert res.status_code == 201
    created = res.json()
    assert created["role"] == "user" and created["status"] == "active"

    # 用户名冲突
    dup = client.post("/api/admin/users", json={"username": "OP1", "password": "op-password-2"})
    assert dup.status_code == 409
    # 弱密码 / 非法用户名 / 非法角色
    assert client.post("/api/admin/users", json={"username": "op2", "password": "short"}).status_code == 422
    assert client.post("/api/admin/users", json={"username": "bad name!", "password": "long-enough-1"}).status_code == 422
    assert client.post("/api/admin/users", json={"username": "op3", "password": "long-enough-1", "role": "root"}).status_code == 422

    # 改角色 + 禁用
    res = client.put(f"/api/admin/users/{created['id']}", json={"role": "admin"})
    assert res.status_code == 200 and res.json()["role"] == "admin"
    res = client.put(f"/api/admin/users/{created['id']}", json={"status": "disabled"})
    assert res.status_code == 200 and res.json()["status"] == "disabled"

    # 重置密码：返回一次性明文，且旧密码失效
    res = client.post(f"/api/admin/users/{created['id']}/reset-password")
    assert res.status_code == 200
    new_password = res.json()["password"]
    stored = db.get_user(created["id"])
    assert not auth.verify_password("op-password-1", stored["salt"], stored["password_hash"])
    assert auth.verify_password(new_password, stored["salt"], stored["password_hash"])

    res = client.delete(f"/api/admin/users/{created['id']}")
    assert res.status_code == 200
    assert db.get_user(created["id"]) is None


def test_cannot_disable_demote_or_delete_last_admin(client, test_user):
    assert client.put(f"/api/admin/users/{test_user['id']}", json={"status": "disabled"}).status_code == 409
    assert client.put(f"/api/admin/users/{test_user['id']}", json={"role": "user"}).status_code == 409
    assert client.delete(f"/api/admin/users/{test_user['id']}").status_code == 409


def test_admin_actions_are_audited(client, test_user):
    res = client.post("/api/admin/users", json={"username": "audit-me", "password": "audit-password-1"})
    assert res.status_code == 201
    uid = res.json()["id"]
    client.delete(f"/api/admin/users/{uid}")

    logs = db.list_audit_logs(limit=50, action_prefix="admin.")
    actions = [l["action"] for l in logs]
    assert "admin.user_create" in actions
    assert "admin.user_delete" in actions
    create_log = next(l for l in logs if l["action"] == "admin.user_create")
    assert create_log["actor_id"] == test_user["id"]
    assert "password" not in create_log["detail"]


def test_audit_endpoint_filter_and_actor_name(client, test_user):
    res = client.get("/api/admin/audit?prefix=admin.")
    assert res.status_code == 200
    for row in res.json():
        assert row["action"].startswith("admin.")
        assert "actor" in row
    res = client.get("/api/admin/overview")
    assert res.status_code == 200
    body = res.json()
    assert body["users"]["total"] >= 1
    assert "security" in body and "auditTotal" in body
