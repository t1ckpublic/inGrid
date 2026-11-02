from __future__ import annotations

import io
import json
import re
import time

from fastapi.testclient import TestClient
from PIL import Image

from app.main import app
from app import db, engine
from app.pipeline import fetch, image_review, llm, ocr, report, synthesis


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


# ---------------------------------------------------------------- 统一扫描（页面源码直送 + 页面图片审查）

UNIFIED_URL = "https://www.amazon.com/dp/B0TEST1234"
UNIFIED_HTML = """
<html><body><main>
  <span id="productTitle">Apple Watch SE 3 保护壳</span>
  <div id="productDescription">Compatible with Apple Watch bands.</div>
</main></body></html>
"""
UNIFIED_HTML_IMAGES = """
<html><body><main>
  <span id="productTitle">Apple Watch SE 3 保护壳</span>
  <div id="productDescription">Compatible with Apple Watch bands.</div>
  <img src="https://images.example.com/main.png">
  <img src="https://images.example.com/detail.png">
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
                "location": "画面中可见的品牌标识" if visual else "文字上下文中的品牌词",
                "problem": "画面可见疑似品牌标识" if visual else "文字上下文含品牌词",
                "recommendation": "人工核实授权", "regulation": "Trademark policy",
            }]}, ensure_ascii=False)
        raise AssertionError(f"unexpected model call: {source}")
    return chat


def stub_page_images(monkeypatch):
    """页面图片下载与 OCR 打桩：两张识别出文字的页面图片（尺寸过 OCR 预筛下限）。"""
    blobs = iter([png(size=(300, 200)), png("blue", size=(300, 200))])
    monkeypatch.setattr(fetch, "download_image", lambda url, **kwargs: next(blobs, None))
    monkeypatch.setattr(ocr, "ocr_image", lambda blob, image_id, settings=None: {
        "imageId": image_id, "text": "Apple Watch", "language": "en", "confidence": 0.9, "regions": []})


def test_scan_mode_reflects_configured_models():
    assert engine.scan_mode({"llm": {}, "vision": {}}) == "rules"
    assert engine.scan_mode({"llm": UNIFIED_LLM, "vision": {}}) == "llm"
    assert engine.scan_mode({"llm": {}, "vision": UNIFIED_VISION}) == "vision"
    assert engine.scan_mode({"llm": UNIFIED_LLM, "vision": UNIFIED_VISION}) == "vision"


def test_scan_mode_endpoint_reports_user_configuration(test_user):
    with TestClient(app) as client:
        assert client.get("/api/scans/mode").json() == {"mode": "rules", "vision": False, "llm": False}
        db.save_settings({"llm": UNIFIED_LLM, "vision": UNIFIED_VISION}, test_user["id"])
        try:
            assert client.get("/api/scans/mode").json() == {"mode": "vision", "vision": True, "llm": True}
        finally:
            db.save_settings({}, test_user["id"])


def test_unified_without_models_is_pure_text_matching():
    task = engine.create_unified(UNIFIED_URL, UNIFIED_HTML,
                                 product_name="Apple Watch SE 3", settings={"llm": {}, "vision": {}})
    rec = wait(task["id"], timeout=15)
    assert rec["task"]["type"] == "unified"
    assert rec["task"]["mode"] == "rules"
    # 未配置模型：不安排任何图片审查阶段，仅页面源码规则匹配
    assert [s["name"] for s in rec["task"]["stages"]] == engine.UNIFIED_PAGE_STAGES + engine.UNIFIED_TAIL_STAGES
    assert [p.get("channel") for p in rec["productList"]] == ["page"]
    page = rec["productList"][0]
    assert page["vision"] == [] and page["textReview"] == []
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


def test_unified_llm_only_reviews_page_and_image_text(monkeypatch):
    monkeypatch.setattr(llm, "chat", stub_models())
    stub_page_images(monkeypatch)
    task = engine.create_unified(UNIFIED_URL, UNIFIED_HTML_IMAGES,
                                 product_name="Apple Watch SE 3", settings={"llm": UNIFIED_LLM, "vision": {}})
    rec = wait(task["id"], timeout=15)
    assert rec["task"]["status"] == "completed"
    assert rec["task"]["mode"] == "llm"
    # 只有语言模型：OCR 图片文字送语言模型，不做独立视觉审查
    assert [s["name"] for s in rec["task"]["stages"]] == (
        engine.UNIFIED_PAGE_STAGES + ["Image text analysis"] + engine.UNIFIED_TAIL_STAGES)
    assert [p.get("channel") for p in rec["productList"]] == ["page"]
    page = rec["productList"][0]
    assert len(page["data"]["imageFiles"]) == 2  # 页面图片从源码提取
    # OCR 记录带状态字段：报告据此显示「OCR：已完成」而非「状态未知」
    assert [r["imageId"] for r in page["ocr"]] == ["IMG-1", "IMG-2"]
    assert all(r["status"] == "completed" for r in page["ocr"])
    assert [r["imageId"] for r in page["textReview"]] == ["IMG-1", "IMG-2"]
    assert all(r["status"] == "completed" for r in page["textReview"])
    assert page["vision"] == []
    assert rec["task"]["coverage"]["path"] == "统一扫描：页面源码审查 + 页面图片文字审查"
    assert rec["task"]["coverage"]["complete"] is True
    assert any(f["source"] == "ocr" for f in rec["findingList"])  # 图片文字经语言模型命中
    assert not any(f["source"] == "vision" for f in rec["findingList"])
    # 两张图片产出证据相同的发现，跨来源去重后只保留一条
    assert rec["task"]["duplicatesRemoved"] == 1
    assert rec["task"]["synthesis"]["status"] == "completed"
    assert rec["task"]["synthesis"]["model"] == "llm"
    html = report.render_report_html(task["id"])
    assert "<h3>页面源码审查</h3>" in html


def test_unified_vision_mode_reviews_page_images_text_and_visual(monkeypatch):
    monkeypatch.setattr(llm, "chat", stub_models())
    stub_page_images(monkeypatch)
    task = engine.create_unified(UNIFIED_URL, UNIFIED_HTML_IMAGES,
                                 product_name="Apple Watch SE 3",
                                 settings={"llm": UNIFIED_LLM, "vision": UNIFIED_VISION})
    rec = wait(task["id"], timeout=20)
    assert rec["task"]["status"] == "completed"
    assert rec["task"]["mode"] == "vision"
    assert [s["name"] for s in rec["task"]["stages"]] == (
        engine.UNIFIED_PAGE_STAGES + engine.UNIFIED_IMAGE_STAGES + engine.UNIFIED_TAIL_STAGES)
    assert [p.get("channel") for p in rec["productList"]] == ["page"]
    page = rec["productList"][0]
    assert all(r["status"] == "completed" for r in page["ocr"])  # OCR 记录带状态字段
    # 双重检测：每张图片既 OCR 文字送语言模型，又送视觉模型独立审查画面
    assert [r["imageId"] for r in page["textReview"]] == ["IMG-1", "IMG-2"]
    assert all(r["status"] == "completed" for r in page["textReview"])
    assert [r["imageId"] for r in page["vision"]] == ["IMG-1", "IMG-2"]
    assert all(r["status"] == "completed" for r in page["vision"])
    assert rec["task"]["coverage"]["path"] == "统一扫描：页面源码审查 + 页面图片审查（OCR 文字 + 独立视觉）"
    assert rec["task"]["coverage"]["complete"] is True
    # 页面源码命中的「Apple」来自内置规则库；图片通道的发现按来源区分
    assert {f["source"] for f in rec["findingList"] if f.get("match") == "Apple"} == {"product_title"}
    assert any(f["source"] == "vision" for f in rec["findingList"])
    assert any(f["source"] == "ocr" for f in rec["findingList"])
    # 两张图片的同类发现证据相同，跨来源去重后各只保留一条
    assert rec["task"]["duplicatesRemoved"] == 2
    assert rec["task"]["synthesis"]["status"] == "completed"
    assert rec["task"]["synthesis"]["model"] == "llm"  # 总结优先用语言模型
    html = report.render_report_html(task["id"])
    assert "<h3>页面源码审查</h3>" in html
    assert "跨来源去重" in html
    assert "AI 综合总结" in html


def test_unified_vision_only_synthesis_falls_back_to_vision_model(monkeypatch):
    monkeypatch.setattr(llm, "chat", stub_models())
    task = engine.create_unified(UNIFIED_URL, UNIFIED_HTML, settings={"llm": {}, "vision": UNIFIED_VISION})
    rec = wait(task["id"], timeout=20)
    assert rec["task"]["mode"] == "vision"
    assert rec["task"]["synthesis"]["status"] == "completed"
    assert rec["task"]["synthesis"]["model"] == "vision"  # 没有语言模型时总结用视觉模型


def test_unified_endpoint_accepts_html_file_part_over_1mb():
    """页面源码以文件部件发送：不受 multipart 文本字段 1MB 上限约束；>8MB 仍 413。"""
    # 填充字节放进 <script>：体积照超 1MB，但页面文本抽取跳过它，管线保持轻快
    big = ("<html><body><main><span id=\"productTitle\">Apple Watch SE 3 保护壳</span>"
           + "<script>" + "x" * (2 * 1024 * 1024) + "</script></main></body></html>")
    with TestClient(app) as client:
        response = client.post("/api/scans/unified",
                               data={"url": UNIFIED_URL, "productName": "Apple Watch SE 3"},
                               files={"html": ("page.html", big, "text/html")})
        assert response.status_code == 201
        task = response.json()
        assert task["type"] == "unified"
        engine.stop(task["id"])
        rec = wait(task["id"], timeout=15)
        assert rec["task"]["status"] in {"stopped", "completed", "failed"}
        too_big = client.post("/api/scans/unified",
                              data={"url": UNIFIED_URL},
                              files={"html": ("page.html", "x" * (9 * 1024 * 1024), "text/html")})
        assert too_big.status_code == 413


def test_cross_source_dedupe_is_deterministic_and_keeps_first():
    page = {"id": "F1", "productId": "P1", "category": "Sensitive words", "match": "Apple",
            "title": "敏感词命中：Apple", "severity": "Medium", "source": "product_title"}
    image = {"id": "F2", "productId": "P1", "category": "Sensitive words", "match": "Apple",
             "title": "敏感词命中：Apple", "severity": "Medium", "source": "ocr", "imageId": "IMG-1"}
    kept, removed = synthesis.dedupe([page, image])
    assert removed == 1
    assert [f["id"] for f in kept] == ["F1"]
    assert kept[0]["sources"] == ["product_title", "ocr"]

