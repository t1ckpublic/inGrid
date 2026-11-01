from __future__ import annotations

import io
import json
import re
import time

from fastapi.testclient import TestClient
from PIL import Image

from app.main import app
from app import db, engine
from app.pipeline import image_review, llm, ocr, report, synthesis


def png(color="red", size=(32, 32)):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


def wait(task_id, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        rec = db.get_record(task_id)
        if rec and rec["task"]["status"] in {"completed", "failed", "stopped"}:
            return rec
        time.sleep(.02)
    return db.get_record(task_id)


def test_multipart_contract_and_image_limits():
    with TestClient(app) as client:
        response = client.post("/api/scans/images", files=[
            ("files", ("looks.jpg", png(), "image/jpeg")),
            ("files", ("second.webp", png("blue"), "image/webp")),
        ], data={"productName": "Widget", "brand": "Brand", "description": "Details", "platform": "Amazon"})
        assert response.status_code == 201
        task = response.json()
        assert task["type"] == "images"
        rec = wait(task["id"])
        product = rec["productList"][0]
        assert product["data"]["imageFiles"] == ["0.png", "1.png"]
        assert [r["imageId"] for r in product["ocr"]] == ["IMG-1", "IMG-2"]
        assert task["id"] == rec["task"]["id"]

        too_many = client.post("/api/scans/images", files=[("files", (f"{i}.png", png(), "image/png")) for i in range(9)])
        assert too_many.status_code == 422
        fake = client.post("/api/scans/images", files=[("files", ("bad.png", b"not-a-png", "image/png"))])
        assert fake.status_code == 422


def test_path_filename_is_never_used_and_delete_cannot_revive():
    with TestClient(app) as client:
        response = client.post("/api/scans/images", files=[("files", ("../../secret.jpg", png(), "image/jpeg"))])
        task_id = response.json()["id"]
        assert response.status_code == 201
        assert client.delete(f"/api/scans/{task_id}").json() == {"ok": True}
        time.sleep(.1)
        assert db.get_record(task_id) is None
        assert client.get(f"/api/scans/{task_id}").status_code == 404


def test_stop_resume_and_restart_are_safe():
    task = engine.create_images([png()])
    stopped = engine.stop(task["id"])
    assert stopped["status"] == "stopped"
    resumed = engine.resume(task["id"])
    assert resumed["status"] == "running"
    rec = wait(task["id"])
    assert rec["task"]["status"] in {"completed", "failed"}
    # 重启的服务会隔离运行中的记录，但不会删除已上传的证据
    rec["task"]["status"] = "running"
    db.save_task(rec["task"])
    assert engine.mark_interrupted() >= 1
    assert db.get_record(task["id"])["task"]["status"] == "stopped"


def test_vision_payload_strict_parse_and_no_text_pass(monkeypatch):
    settings = {"vision": {"provider": "OpenAI-compatible", "apiKey": "secret", "baseUrl": "http://vision.test/v1", "model": "vision"}}
    captured = {}

    def fake_chat(messages, config, **kwargs):
        captured["messages"] = messages
        return '{"issues": [{"imageId": "IMG-1", "severity": "HIGH", "category": "Sensitive content", "location": "visible object", "problem": "risk", "recommendation": "review", "regulation": "policy"}]}'

    monkeypatch.setattr(llm, "chat", fake_chat)
    findings, state = image_review.model_review(png(), "IMG-1", {"id": "P", "name": "x", "data": {}}, "", "Amazon", settings, "vision", lambda: "F")
    assert state["status"] == "completed"
    assert findings[0]["imageId"] == "IMG-1"
    assert findings[0]["source"] == "vision"
    assert any(part.get("type") == "image_url" for part in captured["messages"][1]["content"])

    monkeypatch.setattr(llm, "chat", lambda *args, **kwargs: "not json")
    findings, state = image_review.model_review(png(), "IMG-1", {"id": "P", "name": "x", "data": {}}, "", "Amazon", settings, "vision", lambda: "F")
    assert findings == []
    assert state["status"] == "failed"


def test_coverage_and_incomplete_html_never_pass():
    product = {"id": "P", "data": {"imageFiles": ["0.png"]}, "ocr": [{"imageId": "IMG-1", "status": "completed", "text": ""}], "vision": [{"imageId": "IMG-1", "status": "not_configured"}], "textReview": []}
    coverage = image_review.coverage(product, rules_done=True, finished=True)
    assert coverage["complete"] is False
    assert coverage["warnings"]


# ---------------------------------------------------------------- 统一扫描（页面直送 + 截图直送）

UNIFIED_URL = "https://www.amazon.com/dp/B0TEST1234"
UNIFIED_HTML = """
<html><body><main>
  <span id="productTitle">Apple Watch SE 3 保护壳</span>
  <div id="productDescription">Compatible with Apple Watch bands.</div>
</main></body></html>
"""
UNIFIED_LLM = {"provider": "Custom", "apiKey": "llm-secret", "baseUrl": "https://llm.invalid/v1", "model": "chosen-llm"}
UNIFIED_VISION = {"provider": "Custom", "apiKey": "vision-secret", "baseUrl": "https://vision.invalid/v1", "model": "chosen-vision"}


def stub_models():
    """按调用来源给出各自契约内的合法作答；任何未预期的模型调用直接失败。"""
    def chat(messages, settings, **kwargs):
        source = kwargs.get("source")
        if source == "synthesis":
            return json.dumps({"summary": "总体风险可控，主要来自敏感词。",
                               "keyIssues": ["标题含未授权品牌词"],
                               "actions": ["删除或替换品牌词后重新上架"]}, ensure_ascii=False)
        if source == "adjudicate":
            return json.dumps({"reviews": []})
        if source == "review":
            return json.dumps({"issues": []})
        if source == "rewrite":
            return json.dumps({"title": "合规标题", "bullets": ["合规卖点"], "description": "合规描述",
                               "notes": ["删除了品牌词"]}, ensure_ascii=False)
        if source == "image-review":
            system = str(messages[0].get("content") or "")
            match = re.search(r'must be (null|"[^"]*")', system)
            image_id = None if not match or match.group(1) == "null" else json.loads(match.group(1))
            if image_id is None:
                return json.dumps({"issues": []})
            visual = kwargs.get("section") == "vision"
            return json.dumps({"issues": [{
                "imageId": image_id, "severity": "HIGH", "category": "IP / Trademark",
                "location": "截图中可见的品牌标识" if visual else "文字上下文中的品牌词",
                "problem": "截图可见疑似品牌标识" if visual else "文字上下文含品牌词",
                "recommendation": "人工核实授权", "regulation": "Trademark policy",
            }]}, ensure_ascii=False)
        raise AssertionError(f"unexpected model call: {source}")
    return chat


def test_scan_mode_reflects_configured_models():
    assert engine.scan_mode({"llm": {}, "vision": {}}) == "rules"
    assert engine.scan_mode({"llm": UNIFIED_LLM, "vision": {}}) == "llm"
    assert engine.scan_mode({"llm": {}, "vision": UNIFIED_VISION}) == "vision"
    assert engine.scan_mode({"llm": UNIFIED_LLM, "vision": UNIFIED_VISION}) == "vision"


def test_scan_mode_endpoint_reports_user_configuration(test_user):
    with TestClient(app) as client:
        assert client.get("/api/scans/mode").json() == {
            "mode": "rules", "vision": False, "llm": False, "screenshots": False}
        db.save_settings({"llm": UNIFIED_LLM, "vision": UNIFIED_VISION}, test_user["id"])
        try:
            assert client.get("/api/scans/mode").json() == {
                "mode": "vision", "vision": True, "llm": True, "screenshots": True}
        finally:
            db.save_settings({}, test_user["id"])


def test_unified_without_models_is_pure_text_matching():
    task = engine.create_unified(UNIFIED_URL, UNIFIED_HTML, [png()],
                                 product_name="Apple Watch SE 3", settings={"llm": {}, "vision": {}})
    rec = wait(task["id"], timeout=15)
    assert rec["task"]["type"] == "unified"
    assert rec["task"]["mode"] == "rules"
    assert [p.get("channel") for p in rec["productList"]] == ["page"]  # 未消费截图
    assert rec["task"]["coverage"]["path"] == "统一扫描：页面源码审查"
    assert rec["task"]["coverage"]["complete"] is True
    assert rec["task"]["synthesis"] == {"summary": "", "keyIssues": [], "actions": [], "model": "",
                                       "status": "not_configured",
                                       "message": "未配置语言或视觉模型，仅提供内置规则库的文字匹配结果"}
    assert rec["task"]["duplicatesRemoved"] == 0
    assert {f["source"] for f in rec["findingList"]} == {"product_title"}  # 全部来自内置规则库
    html = report.render_report_html(task["id"])
    assert "未配置语言模型或视觉模型" in html
    assert "<h3>页面源码审查</h3>" in html
    assert "<h3>截图审查</h3>" not in html


def test_unified_llm_only_matches_previous_page_direct_send(monkeypatch):
    monkeypatch.setattr(llm, "chat", stub_models())
    task = engine.create_unified(UNIFIED_URL, UNIFIED_HTML, [png(), png("blue")],
                                 product_name="Apple Watch SE 3", settings={"llm": UNIFIED_LLM, "vision": {}})
    rec = wait(task["id"], timeout=15)
    assert rec["task"]["status"] == "completed"
    assert rec["task"]["mode"] == "llm"
    assert [p.get("channel") for p in rec["productList"]] == ["page"]  # 只有语言模型时不跑截图审查
    assert rec["task"]["coverage"]["path"] == "统一扫描：页面源码审查"
    assert rec["task"]["synthesis"]["status"] == "completed"
    assert rec["task"]["synthesis"]["model"] == "llm"
    assert not any(f["source"] == "vision" for f in rec["findingList"])
    html = report.render_report_html(task["id"])
    assert "<h3>页面源码审查</h3>" in html
    assert "<h3>截图审查</h3>" not in html


def test_unified_vision_mode_runs_both_channels_then_dedupes_and_summarizes(monkeypatch):
    monkeypatch.setattr(llm, "chat", stub_models())
    monkeypatch.setattr(ocr, "ocr_image", lambda blob, image_id, settings=None: {
        "imageId": image_id, "text": "Apple Watch", "language": "en", "confidence": 0.9, "regions": []})
    task = engine.create_unified(UNIFIED_URL, UNIFIED_HTML, [png(), png("blue")],
                                 product_name="Apple Watch SE 3",
                                 settings={"llm": UNIFIED_LLM, "vision": UNIFIED_VISION})
    rec = wait(task["id"], timeout=20)
    assert rec["task"]["status"] == "completed"
    assert rec["task"]["mode"] == "vision"
    assert [p.get("channel") for p in rec["productList"]] == ["page", "screenshot"]
    assert rec["task"]["coverage"]["path"] == "统一扫描：页面源码审查 + 截图审查"
    assert rec["task"]["coverage"]["complete"] is True
    # 页面源码与截图两处都命中的「Apple」只保留一条，另一条如实记为已移除
    assert rec["task"]["duplicatesRemoved"] >= 1
    assert {f["source"] for f in rec["findingList"] if f.get("match") == "Apple"} == {"product_title"}
    assert any(f["source"] == "vision" for f in rec["findingList"])
    assert rec["task"]["synthesis"]["status"] == "completed"
    assert rec["task"]["synthesis"]["model"] == "llm"  # 总结优先用语言模型
    html = report.render_report_html(task["id"])
    assert "<h3>页面源码审查</h3>" in html and "<h3>截图审查</h3>" in html
    assert "跨来源去重" in html
    assert "AI 综合总结" in html


def test_unified_vision_only_synthesis_falls_back_to_vision_model(monkeypatch):
    monkeypatch.setattr(llm, "chat", stub_models())
    task = engine.create_unified(UNIFIED_URL, UNIFIED_HTML, [png()], settings={"llm": {}, "vision": UNIFIED_VISION})
    rec = wait(task["id"], timeout=20)
    assert rec["task"]["mode"] == "vision"
    assert rec["task"]["synthesis"]["status"] == "completed"
    assert rec["task"]["synthesis"]["model"] == "vision"  # 没有语言模型时总结用视觉模型


def test_cross_source_dedupe_is_deterministic_and_keeps_first():
    page = {"id": "F1", "productId": "P1", "category": "Sensitive words", "match": "Apple",
            "title": "敏感词命中：Apple", "severity": "Medium", "source": "product_title"}
    shot = {"id": "F2", "productId": "P2", "category": "Sensitive words", "match": "Apple",
            "title": "敏感词命中：Apple", "severity": "Medium", "source": "ocr", "imageId": "IMG-1"}
    kept, removed = synthesis.dedupe([page, shot])
    assert removed == 1
    assert [f["id"] for f in kept] == ["F1"]
    assert kept[0]["sources"] == ["product_title", "ocr"]

