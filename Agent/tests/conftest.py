"""All tests use disposable SQLite/images and mocked providers; never user APIs."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

# 必须在导入 app 之前设置：导入 db 时绝不能碰到已部署的库
_TEST_DATA = tempfile.TemporaryDirectory(prefix="compliance-images-tests-")
os.environ["AGENT_DATA_DIR"] = _TEST_DATA.name
for name in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "VISION_API_KEY", "VISION_BASE_URL", "VISION_MODEL", "VISION_PROVIDER"):
    os.environ.pop(name, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import auth, db, engine
from app.config import IMAGES_DIR
from app.pipeline import llm, ocr


@pytest.fixture(scope="session")
def test_user():
    """全部既有测试共用的属主用户（通过 dependency_overrides 注入，不走登录流程）。"""
    salt, digest = auth.hash_password("test-password-123")
    return db.create_user(username="tester", password_hash=digest, salt=salt, role="admin")


@pytest.fixture(autouse=True)
def authenticated(test_user):
    """既有测试聚焦业务逻辑：默认以 test_user 身份注入认证依赖。
    认证/越权行为本身的测试在自己的用例里清除 overrides 后走真实登录流程。"""
    from app.main import app

    app.dependency_overrides[auth.current_user] = lambda: test_user
    app.dependency_overrides[auth.require_csrf] = lambda: None
    yield
    app.dependency_overrides.clear()


@pytest.fixture(scope="session", autouse=True)
def close_test_database():
    yield
    db._conn.close()
    _TEST_DATA.cleanup()


@pytest.fixture(autouse=True)
def isolated_state(monkeypatch):
    import shutil

    # 拦截任何意外网络路径：测试会显式替换这些接缝
    def no_network(*args, **kwargs):
        raise AssertionError("External APIs are forbidden in tests")

    monkeypatch.setattr(llm, "chat", no_network)
    monkeypatch.setattr(ocr, "ocr_image", lambda blob, iid, settings=None: {
        "imageId": iid, "text": "", "language": "unknown", "confidence": 0.0, "regions": [],
    })
    for rec in db.list_records():
        engine.stop(rec["task"]["id"])
        db.delete_record(rec["task"]["id"])
    with db._lock:
        db._conn.execute("DELETE FROM settings")
        db._conn.commit()
    shutil.rmtree(IMAGES_DIR, ignore_errors=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    yield
    with engine._lock:
        events = list(engine._stops.values())
        threads = list(engine._threads.values())
    for event in events:
        event.set()
    for thread in threads:
        thread.join(timeout=2)
    for rec in db.list_records():
        db.delete_record(rec["task"]["id"])
