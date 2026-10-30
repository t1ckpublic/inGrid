"""同类型多配置 + 模型池轮询故障转移的单元与接口测试。

不发起任何外部网络请求：所有 provider 接缝都被替换。
"""
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.pipeline import llm, model_pool, ocr
from test_images_backend import png

# 收集期捕获：conftest 的 autouse fixture 会在每个用例里把这些接缝替换掉
REAL_CHAT = llm.chat
REAL_OCR_IMAGE = ocr.ocr_image

SECTIONS = ("llm", "vision", "ocr")


def profile(pid: str, **over) -> dict:
    base = {
        "id": pid, "name": pid, "provider": "OpenAI", "apiKey": "k-" + pid,
        "baseUrl": "https://host/" + pid + "/v1", "model": "m-" + pid,
        "timeout": 30, "retries": 0, "priority": 0, "enabled": True,
    }
    base.update(over)
    return base


def flat(p: dict) -> dict:
    if not p:
        return {}
    return {"profileId": p["id"], "provider": p["provider"], "apiKey": p["apiKey"],
            "baseUrl": p["baseUrl"], "model": p["model"],
            "timeout": p["timeout"], "retries": p["retries"]}


def make(section: str, profiles: list[dict], enabled: bool = True, active: str | None = None) -> dict:
    """构造一份"多配置"设置：某段落多条 profile，其余段落为空。"""
    profs = {s: [] for s in SECTIONS}
    profs[section] = profiles
    act = {s: "" for s in SECTIONS}
    act[section] = active or (profiles[0]["id"] if profiles else "")
    out = {"llmProfiles": profs, "activeProfile": act, "modelPool": {"enabled": enabled}}
    out[section] = flat(profiles[0]) if profiles else {}
    return out


@pytest.fixture(autouse=True)
def clean_pool():
    model_pool.reset()
    yield
    model_pool.reset()


# ---------------- 池候选顺序 ----------------


def test_pool_disabled_uses_active_profile_only():
    """池关闭（默认）时只返回激活配置，行为与改造前完全一致。"""
    settings = make("llm", [profile("A"), profile("B")], enabled=False, active="B")
    settings["llm"] = flat(profile("B"))
    cands = model_pool.candidates(settings, "llm")
    assert len(cands) == 1
    assert cands[0]["model"] == "m-B"


def test_pool_enabled_orders_by_priority_and_skips_disabled():
    settings = make("llm", [profile("A", priority=2), profile("B", priority=1), profile("C", enabled=False)])
    assert [c["profileId"] for c in model_pool.candidates(settings, "llm")] == ["B", "A"]


def test_pool_uses_all_profiles_when_every_one_is_disabled():
    """全部停用时不至于无候选：回退为按原顺序全部尝试。"""
    settings = make("llm", [profile("A", enabled=False), profile("B", enabled=False)])
    assert [c["profileId"] for c in model_pool.candidates(settings, "llm")] == ["A", "B"]


# ---------------- 失败计数 / 熔断 / 半开 ----------------


def test_failures_trip_profile_to_the_back():
    settings = make("llm", [profile("A", priority=0), profile("B", priority=1)])
    for _ in range(model_pool.MAX_FAILS):
        model_pool.report_failure("A", "boom")
    assert [c["profileId"] for c in model_pool.candidates(settings, "llm")] == ["B", "A"]
    item = next(i for i in model_pool.status(settings)["llm"] if i["id"] == "A")
    assert item["tripped"] is True
    assert item["fails"] >= model_pool.MAX_FAILS
    assert item["cooldownRemaining"] > 0
    assert item["lastError"] == "boom"


def test_success_clears_failure_state():
    model_pool.report_failure("A", "x")
    model_pool.report_failure("A", "x")
    model_pool.report_success("A")
    item = next(i for i in model_pool.status(make("llm", [profile("A")]))["llm"] if i["id"] == "A")
    assert item["fails"] == 0 and item["tripped"] is False


def test_cooldown_expiry_auto_half_opens(monkeypatch):
    """冷却到期后半开：无需人工干预即可重新参与并按优先级排序。"""
    monkeypatch.setattr(model_pool, "COOLDOWN_SECS", 0.0)
    settings = make("llm", [profile("A", priority=0), profile("B", priority=5)])
    for _ in range(model_pool.MAX_FAILS):
        model_pool.report_failure("A", "x")
    assert [c["profileId"] for c in model_pool.candidates(settings, "llm")] == ["A", "B"]
    item = next(i for i in model_pool.status(settings)["llm"] if i["id"] == "A")
    assert item["tripped"] is False and item["fails"] == 0


def test_manual_reset_by_id_and_all():
    for _ in range(model_pool.MAX_FAILS):
        model_pool.report_failure("A")
    assert next(i for i in model_pool.status(make("llm", [profile("A")]))["llm"] if i["id"] == "A")["tripped"] is True

    model_pool.reset(["A"])
    assert next(i for i in model_pool.status(make("llm", [profile("A")]))["llm"] if i["id"] == "A")["tripped"] is False

    for pid in ("A", "B"):
        for _ in range(model_pool.MAX_FAILS):
            model_pool.report_failure(pid)
    model_pool.reset()
    status = model_pool.status(make("llm", [profile("A"), profile("B")]))
    assert all(not i["tripped"] for i in status["llm"])


# ---------------- 数据模型归一（db.py） ----------------


def test_normalize_profiles_migrates_flat_field():
    settings = {"llm": {"provider": "OpenAI", "apiKey": "k", "baseUrl": "https://h/v1", "model": "m"}}
    db._normalize_profiles(settings)
    entries = settings["llmProfiles"]["llm"]
    assert len(entries) == 1
    assert entries[0]["model"] == "m"
    assert entries[0]["timeout"] == 120 and entries[0]["retries"] == 2
    assert settings["activeProfile"]["llm"] == entries[0]["id"]
    # 其余段落由默认值补出，UI 不会拿到空数组
    assert settings["llmProfiles"]["vision"] and settings["llmProfiles"]["ocr"][0]["model"] == "ch_PP-OCRv4"


def test_normalize_keeps_existing_and_repairs_broken_active():
    settings = {
        "llmProfiles": {"llm": [{"id": "X", "model": "mx", "retries": 0}]},
        "activeProfile": {"llm": "GONE"},
    }
    db._normalize_profiles(settings)
    assert [p["id"] for p in settings["llmProfiles"]["llm"]] == ["X"]
    assert settings["activeProfile"]["llm"] == "X"          # 失效的 active 回落到首条
    assert settings["llmProfiles"]["vision"][0]["id"]       # 缺失段落补齐
    db._apply_active_profile(settings)
    assert settings["llm"]["profileId"] == "X"
    assert settings["llm"]["model"] == "mx" and settings["llm"]["retries"] == 0


# ---------------- 消费方接入 ----------------


def test_chat_fails_over_between_profiles_and_reports_failure(monkeypatch):
    monkeypatch.setattr(llm, "chat", REAL_CHAT)
    seen: list[str] = []

    def fake_chat_once(cfg, messages, **kwargs):
        seen.append(cfg.get("profileId"))
        if cfg.get("profileId") == "A":
            raise httpx.HTTPError("boom")
        return "ok-from-B"

    monkeypatch.setattr(llm, "chat_once", fake_chat_once)
    settings = make("llm", [profile("A"), profile("B", priority=1)], enabled=True)
    assert llm.chat([{"role": "user", "content": "hi"}], settings) == "ok-from-B"
    assert seen == ["A", "B"]
    assert next(i for i in model_pool.status(settings)["llm"] if i["id"] == "A")["fails"] == 1


def test_ocr_prefers_remote_engine_and_records_selection(monkeypatch):
    monkeypatch.setattr(ocr, "ocr_image", REAL_OCR_IMAGE)
    seen: list[str] = []

    def fake_chat_once(cfg, messages, **kwargs):
        seen.append(cfg.get("profileId"))
        return "INVOICE 2026"

    monkeypatch.setattr(llm, "chat_once", fake_chat_once)
    cfg = profile("O1", provider="OpenAI-compatible", model="m-o1")
    result = ocr.ocr_image(png(), "IMG-1", make("ocr", [cfg]))
    assert result["text"] == "INVOICE 2026"
    assert result["confidence"] > 0 and result["regions"]
    assert seen == ["O1"]


def test_ocr_status_reports_remote_engine_without_network():
    settings = make("ocr", [profile("O1", provider="OpenAI-compatible", model="m-o1")])
    status = ocr.ocr_status(settings)
    assert status["ok"] is True and "Remote OCR" in status["engine"]


def test_ocr_local_provider_ignores_base_url():
    """provider 指向内置引擎时即便填了 baseUrl 也不能被当作远程接口调用。"""
    assert ocr._is_remote({"provider": "Built-in RapidOCR", "baseUrl": "https://h/v1", "model": "m"}) is False
    assert ocr._is_remote({"provider": "OpenAI-compatible", "baseUrl": "https://h/v1", "model": "m"}) is True
    assert ocr._is_remote({"provider": "OpenAI-compatible", "baseUrl": "", "model": "m"}) is False


def test_list_models_parses_provider_response(monkeypatch):
    class Response:
        status_code = 200

        def json(self):
            return {"data": [{"id": "m1"}, {"id": "m2"}, {"bad": 1}]}

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, headers=None):
            return Response()

    monkeypatch.setattr(llm.httpx, "Client", Client)
    out = llm.list_models({"apiKey": "k", "baseUrl": "https://h/v1"})
    assert out["ok"] is True and out["models"] == ["m1", "m2"]
    # 未配置端点 → 直接失败，不发请求
    assert llm.list_models({"apiKey": "", "baseUrl": ""})["ok"] is False


# ---------------- HTTP 接口 ----------------


def _payload():
    return {
        "llmProfiles": {"llm": [profile("A"), profile("B")], "vision": [], "ocr": []},
        "activeProfile": {"llm": "A", "vision": "", "ocr": ""},
        "modelPool": {"enabled": True},
        "llm": flat(profile("A")),
    }


def test_api_masks_every_profile_key_and_unmerges_by_id(test_user):
    with TestClient(app) as client:
        assert client.put("/api/settings", json=_payload()).status_code == 200
        got = client.get("/api/settings").json()
        assert all(p["apiKey"].startswith("****") for p in got["llmProfiles"]["llm"])
        assert "k-A" not in str(got) and "k-B" not in str(got)

        # 回传脱敏串（用户只改了名字）→ 已存明文必须保留
        got["llmProfiles"]["llm"][0]["name"] = "renamed"
        assert client.put("/api/settings", json=got).status_code == 200
        stored = db.get_settings(test_user["id"])["llmProfiles"]["llm"]
        assert stored[0]["name"] == "renamed" and stored[0]["apiKey"] == "k-A"
        assert stored[1]["apiKey"] == "k-B"


def test_api_pool_status_and_reset(test_user):
    with TestClient(app) as client:
        assert client.put("/api/settings", json=_payload()).status_code == 200
        for _ in range(model_pool.MAX_FAILS):
            model_pool.report_failure("A", "boom")

        status = client.get("/api/settings/pool").json()
        assert status["enabled"] is True
        a = next(i for i in status["llm"] if i["id"] == "A")
        assert a["tripped"] is True and a["fails"] == model_pool.MAX_FAILS

        assert client.post("/api/settings/pool/reset", json={"profileId": "A"}).status_code == 200
        status = client.get("/api/settings/pool").json()
        assert next(i for i in status["llm"] if i["id"] == "A")["tripped"] is False


def test_api_test_uses_key_of_named_profile(monkeypatch):
    seen: dict = {}

    def fake_test_connection(settings):
        seen.update(settings)
        return {"ok": True, "latencyMs": 0, "message": "ok"}

    monkeypatch.setattr(llm, "test_connection", fake_test_connection)
    with TestClient(app) as client:
        assert client.put("/api/settings", json=_payload()).status_code == 200
        res = client.post("/api/settings/test", json={"kind": "llm", "profileId": "B"})
        assert res.status_code == 200 and res.json()["ok"] is True
        # 未传明文 key → 回退到 B 这条已存配置的密钥与地址
        assert seen["llm"]["apiKey"] == "k-B"
        assert seen["llm"]["baseUrl"] == "https://host/B/v1"


def test_api_settings_models_delegates_to_provider(monkeypatch):
    monkeypatch.setattr(llm, "list_models", lambda cfg: {"ok": True, "models": ["a", "b"], "message": "2 models"})
    with TestClient(app) as client:
        res = client.post("/api/settings/models", json={"kind": "llm", "baseUrl": "https://h/v1", "apiKey": "k"})
        assert res.status_code == 200 and res.json()["models"] == ["a", "b"]
