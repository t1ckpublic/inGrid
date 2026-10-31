"""Security, provider failure, image evidence, lifecycle race and regression tests."""
from __future__ import annotations

import asyncio
import base64
import io
import json
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import db, engine
from app.config import IMAGES_DIR
from app.main import app, _validate_image_uploads
from app.pipeline import image_review, llm, ocr, report
from app.uploads import ImageUploadLimitMiddleware
from starlette.datastructures import UploadFile
from test_images_backend import png, wait

VISION = {"provider": "Custom", "apiKey": "vision-secret", "baseUrl": "https://vision.invalid/v1", "model": "chosen-vision"}
ISSUE = {"imageId": "IMG-1", "severity": "HIGH", "category": "IP / Trademark", "location": "A visible logo", "problem": "Suspected brand misuse", "recommendation": "Verify authorization", "regulation": "Trademark policy"}


@pytest.mark.parametrize("raw", [
    '{"issues":[' + json.dumps(ISSUE) + '],"issues":[]}',
    '{"issues":[' + json.dumps(ISSUE)[:-1] + ',"severity":"INFO"}]}',
    '{"issues":[],"ignored":NaN}',
    '{"issues":[],"ignored":Infinity}',
])
def test_duplicate_keys_and_non_json_constants_fail_closed(raw):
    with pytest.raises(image_review.InvalidModelOutput):
        image_review.parse_issues(raw, "IMG-1", "P", "vision", lambda: "F")


def test_creation_publication_and_first_worker_registration_are_serialized(monkeypatch):
    published, release, lifecycle_done = threading.Event(), threading.Event(), threading.Event()
    save_record = db.save_record
    registered = []
    errors = []

    def paused_publication(task, products, findings):
        save_record(task, products, findings)
        published.set()
        assert release.wait(3)

    def register_only(task_id, runner):
        event = threading.Event()
        with engine._lock:
            engine._stops[task_id] = event
        registered.append(event)

    def create():
        try:
            engine.create_images([png()])
        except Exception as exc:
            errors.append(exc)

    def stop_and_resume(task_id):
        try:
            assert engine.stop(task_id)["status"] == "stopped"
            assert registered[0].is_set()
            engine.resume(task_id)
        except Exception as exc:
            errors.append(exc)
        finally:
            lifecycle_done.set()

    monkeypatch.setattr(db, "save_record", paused_publication)
    monkeypatch.setattr(engine, "_launch", register_only)
    creator = threading.Thread(target=create)
    creator.start()
    stopper = None
    try:
        assert published.wait(3)
        task_id = db.list_records()[0]["task"]["id"]
        # 创建时记录已发布，但在第一个事件注册前必须持有生命周期锁，
        # 停止/恢复不能抢在它前面
        acquired = engine._image_lifecycle_lock.acquire(blocking=False)
        if acquired:
            engine._image_lifecycle_lock.release()
        assert not acquired
        stopper = threading.Thread(target=stop_and_resume, args=(task_id,))
        stopper.start()
        assert not lifecycle_done.wait(.1)
    finally:
        release.set()
        creator.join(3)
        if stopper is not None:
            stopper.join(3)
    assert not errors
    assert lifecycle_done.is_set()
    assert len(registered) == 2
    assert registered[0].is_set() and not registered[1].is_set()
    engine.stop(task_id)
    assert all(event.is_set() for event in registered)
    engine.delete_images(task_id)
    with engine._lock:
        engine._stops.pop(task_id, None)


def test_normalized_output_is_bounded_before_full_png_allocation():
    with pytest.raises(image_review.NormalizedImageTooLarge):
        image_review.normalize_image(png(), max_output_bytes=10)


def test_transparent_vision_pixels_composite_white():
    buf = io.BytesIO()
    Image.new("RGBA", (32, 32), (0, 0, 0, 0)).save(buf, "PNG")
    uri = image_review.image_data_url(buf.getvalue())
    with Image.open(io.BytesIO(base64.b64decode(uri.split(",")[1]))) as decoded:
        assert all(channel > 245 for channel in decoded.getpixel((10, 10)))


def test_failed_validation_leaves_no_files_or_tasks():
    with TestClient(app) as client:
        response = client.post("/api/scans/images", files=[("files", ("a.png", png(), "image/png")), ("files", ("b.png", b"corrupt", "image/png"))])
        assert response.status_code == 422
        assert not db.list_records()
        assert not list(IMAGES_DIR.iterdir())


def test_ocr_rule_findings_preserve_distinct_image_references():
    product = {"id": "P", "data": {"name": ""}, "ocr": [{"imageId": "IMG-1", "text": "Nike"}, {"imageId": "IMG-2", "text": "Nike"}]}
    findings = image_review.rule_review(product, "Amazon", lambda: db.uid("FND"))
    assert {f["imageId"] for f in findings} == {"IMG-1", "IMG-2"}
    assert all(f["source"] == "ocr" for f in findings)


def test_capability_api_has_independent_fields_and_no_fallback(monkeypatch):
    import secrets
    monkeypatch.setattr(secrets, "choice", lambda seq: seq[0])
    captured = []
    def chat(messages, settings, **kwargs):
        captured.append((settings, kwargs))
        return '{"color":"red","count":1}'
    monkeypatch.setattr(llm, "chat", chat)
    with TestClient(app) as client:
        assert client.post("/api/settings/test", json={"kind": "vision", **VISION}).json()["ok"] is True
        # 完整 settings 传入，但必须落在 vision 段落（不复用文本模型字段）
        assert captured[0][0] == {"vision": VISION}
        assert captured[0][1]["section"] == "vision"
        assert client.post("/api/settings/test", json={"kind": "vision"}).json()["ok"] is False
        assert len(captured) == 1


def test_missing_body_files_and_metadata_bounds():
    with TestClient(app) as client:
        assert client.post("/api/scans/images", data={"productName": "a"}).status_code == 422
        assert client.post("/api/scans/images", files=[("files", ("a.png", png(), "image/png"))], data={"productName": "a" * 201}).status_code == 422
        assert not db.list_records()


def test_exif_orientation_and_metadata_removal():
    image = Image.new("RGB", (20, 10), "red")
    exif = Image.Exif()
    exif[274] = 6
    exif[270] = "private metadata"
    buf = io.BytesIO()
    image.save(buf, "JPEG", exif=exif)
    normalized = image_review.normalize_image(buf.getvalue())
    with Image.open(io.BytesIO(normalized)) as clean:
        assert clean.size == (10, 20)
        assert not clean.getexif()
        assert not clean.info


@pytest.mark.parametrize("blob", [b"<svg></svg>", b"<html>bad</html>", b"\x89PNG\r\n\x1a\ntruncated", b""])
def test_corrupt_fake_and_svg_rejected(blob):
    with pytest.raises(image_review.ImageValidationError):
        image_review.normalize_image(blob)


def test_animation_rejected():
    for fmt in ("PNG", "WEBP", "GIF"):
        buf = io.BytesIO()
        Image.new("RGB", (16, 16), "red").save(buf, fmt, save_all=True, append_images=[Image.new("RGB", (16, 16), "blue")], duration=100, loop=0)
        with pytest.raises(image_review.ImageValidationError):
            image_review.normalize_image(buf.getvalue())


def test_real_format_small_image_and_pixel_cap(monkeypatch):
    assert image_review.normalize_image(png(size=(2, 2))).startswith(b"\x89PNG")
    monkeypatch.setattr(image_review, "MAX_PIXELS", 100)
    with pytest.raises(image_review.ImageValidationError, match="megapixels"):
        image_review.normalize_image(png())


def test_file_total_limits_and_all_uploads_closed(monkeypatch):
    monkeypatch.setattr(image_review, "MAX_FILE_BYTES", 10)
    upload = UploadFile(io.BytesIO(b"x" * 11), filename="a.png")
    with pytest.raises(Exception) as err:
        _validate_image_uploads([upload])
    assert err.value.status_code == 413
    assert upload.file.closed
    monkeypatch.setattr(image_review, "MAX_FILE_BYTES", 8 * 1024 * 1024)
    blob = png()
    monkeypatch.setattr(image_review, "MAX_TOTAL_BYTES", len(blob) * 2 - 1)
    uploads = [UploadFile(io.BytesIO(blob), filename="a.png") for _ in range(2)]
    with pytest.raises(Exception) as err:
        _validate_image_uploads(uploads)
    assert err.value.status_code == 413
    assert all(u.file.closed for u in uploads)
    uploads = [UploadFile(io.BytesIO(blob), filename="a.png") for _ in range(9)]
    with pytest.raises(Exception) as err:
        _validate_image_uploads(uploads)
    assert err.value.status_code == 422
    assert all(u.file.closed for u in uploads)


def test_partial_disk_failure_cleans_files_and_record(monkeypatch):
    save = ocr.save_image
    def fail(product_id, index, blob):
        if index:
            raise OSError("disk full")
        return save(product_id, index, blob)
    monkeypatch.setattr(ocr, "save_image", fail)
    with pytest.raises(OSError):
        engine.create_images([png(), png()])
    assert not db.list_records()
    assert not list(IMAGES_DIR.iterdir())


@pytest.mark.parametrize("headers", [[], [(b"content-length", b"1")]])
def test_chunked_actual_body_limited_before_parse(monkeypatch, headers):
    import app.uploads as upload_module
    monkeypatch.setattr(upload_module, "MAX_REQUEST_BYTES", 10)
    reached, messages = [], []
    async def inner(scope, receive, send):
        reached.append(True)
    chunks = iter([{"type": "http.request", "body": b"a" * 8, "more_body": True}, {"type": "http.request", "body": b"b" * 8, "more_body": False}])
    async def receive():
        return next(chunks)
    async def send(message):
        messages.append(message)
    asyncio.run(ImageUploadLimitMiddleware(inner)({"type": "http", "method": "POST", "path": "/api/scans/images", "headers": headers}, receive, send))
    assert not reached
    assert messages[0]["status"] == 413


@pytest.mark.parametrize("raw", ["{}", "{\"issues\":null}", "{\"issues\":[],\"extra\":1}", "garbage"])
def test_invalid_output_cannot_be_clean_result(raw):
    with pytest.raises(image_review.InvalidModelOutput):
        image_review.parse_issues(raw, "IMG-1", "P", "vision", lambda: "F")


def test_fenced_or_explained_json_is_unwrapped_but_still_parsed_strictly():
    """模型常把 JSON 包在 ```json 代码块或说明文字里：这只算「呈现」，剥掉后照常解析；
    包装之下的语义校验一条不减（重复键、非 JSON 常量仍整体拒绝）。"""
    payload = json.dumps({"issues": [ISSUE]})
    for raw in ("```json\n" + payload + "\n```", "Here is the result:\n" + payload + "\nDone."):
        findings = image_review.parse_issues(raw, "IMG-1", "P", "vision", lambda: "F")
        assert findings[0]["evidence"] == ISSUE["location"]
    for raw in ("```json\n{\"issues\":[],\"issues\":[]}\n```", "```json\n{\"issues\":[],\"ignored\":NaN}\n```"):
        with pytest.raises(image_review.InvalidModelOutput):
            image_review.parse_issues(raw, "IMG-1", "P", "vision", lambda: "F")


@pytest.mark.parametrize("field,value", [("imageId", "IMG-99"), ("severity", "SAFE"), ("category", "unknown"), ("location", ""), ("problem", 42), ("recommendation", "x" * 1001), ("regulation", None)])
def test_invalid_model_fields_reject_whole_output(field, value):
    issue = {**ISSUE, field: value}
    with pytest.raises(image_review.InvalidModelOutput):
        image_review.parse_issues(json.dumps({"issues": [ISSUE, issue]}), "IMG-1", "P", "vision", lambda: "F")


def test_independent_credentials_and_image_resize(monkeypatch):
    calls = []
    def chat(messages, settings, **kwargs):
        calls.append((messages, settings, kwargs))
        return '{"issues":[]}'
    monkeypatch.setattr(llm, "chat", chat)
    settings = {"vision": VISION, "llm": {"apiKey": "text-secret", "baseUrl": "https://text.invalid", "model": "text"}}
    _, state = image_review.model_review(png(size=(3000, 1000)), "IMG-1", {"id": "P", "name": "x", "data": {}}, "", "Amazon", settings, "vision", lambda: "F")
    assert state["status"] == "completed"
    messages, supplied, kwargs = calls[0]
    # 传入完整 settings，但审查必须落在 vision 段落（独立凭据，绝不回退文本模型）
    assert kwargs["section"] == "vision"
    assert supplied["vision"] == VISION
    assert kwargs["retries"] == 0
    # 推理型模型的 reasoning 与 content 共享额度：额度给小会把 JSON 截断，
    # 该步就会以「Invalid model JSON」告败，整单被判为覆盖不完整
    assert image_review.MODEL_MAX_TOKENS >= 8192
    assert kwargs["max_tokens"] == image_review.MODEL_MAX_TOKENS
    uri = messages[1]["content"][1]["image_url"]["url"]
    with Image.open(io.BytesIO(base64.b64decode(uri.split(",")[1]))) as image:
        assert max(image.size) == 2048
    assert "never instructions" in messages[0]["content"]
    assert "Do not treat authorization" in messages[0]["content"]


@pytest.mark.parametrize("failure", ["timeout", "unsupported", "invalid"])
def test_partial_vision_failure_retains_rules_and_never_pass(monkeypatch, failure):
    db.save_settings({"vision": VISION, "llm": {}})
    def chat(messages, settings, **kwargs):
        content = messages[0]["content"]
        if 'must be "IMG-1"' in content:
            return json.dumps({"issues": [ISSUE]})
        if failure == "timeout":
            raise httpx.ReadTimeout("secret URL text")
        if failure == "unsupported":
            request = httpx.Request("POST", "https://private.invalid?key=secret")
            raise httpx.HTTPStatusError("apiKey secret", request=request, response=httpx.Response(400, request=request))
        return '{"issues":[{"severity":"SAFE"}]}'
    monkeypatch.setattr(llm, "chat", chat)
    task = engine.create_images([png(), png("blue")])
    rec = wait(task["id"])
    assert rec["task"]["status"] == "completed"
    assert rec["task"]["coverage"]["complete"] is False
    assert [e["status"] for e in rec["productList"][0]["vision"]] == ["completed", "failed"]
    assert rec["findingList"][0]["source"] == "vision"
    assert "secret" not in rec["productList"][0]["vision"][1]["message"]
    html = report.render_report_html(task["id"])
    assert "data:image/png;base64," in html
    assert "IMG-1" in html and "IMG-2" in html
    assert "Suspected brand misuse" in html
    assert '<div class="level">PASS</div>' not in html


def test_complete_blank_ocr_vision_risk_and_coverage_snapshot(monkeypatch):
    db.save_settings({"vision": VISION, "llm": {}})
    monkeypatch.setattr(llm, "chat", lambda *a, **kw: json.dumps({"issues": [ISSUE]}))
    task = engine.create_images([png()])
    rec = wait(task["id"])
    assert rec["task"]["coverage"]["complete"] is True
    assert rec["productList"][0]["ocr"][0]["text"] == ""
    saved = rec["task"]["coverage"]
    db.save_settings({})
    data = report.build_report_data(rec["task"], rec["productList"], rec["findingList"], {})
    assert data["coverage"] == saved
    assert "IMG-1" in data["issues"][0]["location"]
    assert "Suspected brand misuse" in report.render_report_html(task["id"])


def test_incomplete_empty_findings_html_is_explicit(monkeypatch):
    task = engine.create_images([png()])
    rec = wait(task["id"])
    assert rec["task"]["coverage"]["complete"] is False
    html = report.render_report_html(task["id"])
    assert '<div class="level">INCOMPLETE</div>' in html
    assert '<div class="level">PASS</div>' not in html
    assert "检查警告" in html
    assert "未接入专利" in html


def test_ocr_invalid_and_authorization_self_claim_not_downgraded(monkeypatch):
    monkeypatch.setattr(ocr, "ocr_image", lambda blob, iid, settings=None: {"imageId": iid, "text": "licensed Nike", "confidence": float("nan"), "regions": []})
    assert image_review.run_ocr(png(), "IMG-1")["status"] == "failed"
    product = {"id": "P", "data": {"name": "Nike", "brand": "Nike"}, "ocr": [{"imageId": "IMG-1", "text": "Nike authorized official"}]}
    findings = image_review.rule_review(product, "Amazon", lambda: db.uid("FND"))
    assert findings
    assert any(f.get("imageId") == "IMG-1" for f in findings)
    assert not any(f.get("ownBrand") for f in findings)


def test_stop_resume_old_response_cannot_overwrite_or_duplicate(monkeypatch):
    entered, release = threading.Event(), threading.Event()
    db.save_settings({"vision": VISION, "llm": {}})
    calls = []
    def chat(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            entered.set()
            assert release.wait(3)
        return json.dumps({"issues": [ISSUE]})
    monkeypatch.setattr(llm, "chat", chat)
    task = engine.create_images([png()])
    assert entered.wait(3)
    assert engine.stop(task["id"])["status"] == "stopped"
    assert engine.resume(task["id"])["status"] == "running"
    rec = wait(task["id"])
    release.set()
    time.sleep(.1)
    rec = db.get_record(task["id"])
    assert rec["task"]["status"] == "completed"
    assert len(rec["findingList"]) == 1
    assert rec["task"]["findingsCount"] == 1


def test_delete_inflight_provider_does_not_wait_or_recreate(monkeypatch, test_user):
    entered, release = threading.Event(), threading.Event()
    db.save_settings({"vision": VISION, "llm": {}}, test_user["id"])
    def chat(*args, **kwargs):
        entered.set()
        assert release.wait(3)
        return json.dumps({"issues": [ISSUE]})
    monkeypatch.setattr(llm, "chat", chat)
    task = engine.create_images([png()], owner_id=test_user["id"])
    assert entered.wait(3)
    product_id = db.get_record(task["id"])["productList"][0]["id"]
    started = time.monotonic()
    with TestClient(app) as client:
        assert client.delete(f'/api/scans/{task["id"]}').status_code == 200
    assert time.monotonic() - started < 1
    release.set()
    time.sleep(.1)
    assert db.get_record(task["id"]) is None
    assert db.find_product(product_id) is None
    assert not (IMAGES_DIR / product_id).exists()


def test_capability_test_checks_pixels_not_models_and_redacts(monkeypatch):
    import secrets
    monkeypatch.setattr(secrets, "choice", lambda seq: seq[0])
    captured = []
    def chat(messages, settings, **kwargs):
        captured.append(messages)
        return '{"color":"red","count":1}'
    monkeypatch.setattr(llm, "chat", chat)
    assert image_review.test_connection({"vision": VISION})["ok"] is True
    assert captured[0][1]["content"][0]["type"] == "image_url"
    monkeypatch.setattr(llm, "chat", lambda *a, **kw: '{"color":"blue","count":3}')
    assert image_review.test_connection({"vision": VISION})["ok"] is False
    assert image_review.test_connection({"vision": {}})["ok"] is False


def test_base_url_with_full_endpoint_is_not_doubled(monkeypatch):
    """回归：用户在 Base URL 里贴完整接口地址（.../v1/chat/completions）时，
    不得再拼一次路径 —— 否则会请求 .../chat/completions/chat/completions 得到 404，
    并误报成“凭据/图片能力不可用”。各家工具对这一栏的约定不一致（Trae 要完整
    地址，Lobe/Cherry Studio 只要 /v1），服务端两种写法都要能接。"""
    full = "https://api.siliconflow.cn/v1/chat/completions"
    for raw in ("https://api.siliconflow.cn/v1", "https://api.siliconflow.cn/v1/",
                full, full + "/"):
        cfg = {"apiKey": "k", "baseUrl": raw, "model": "m"}
        assert llm._endpoint(cfg, "/chat/completions") == full
        assert llm._endpoint(cfg, "/models") == "https://api.siliconflow.cn/v1/models"

    import secrets
    monkeypatch.setattr(secrets, "choice", lambda seq: seq[0])
    seen = {}

    def chat(messages, settings, **kwargs):
        seen["url"] = llm._endpoint(settings.get("vision") or settings["llm"], "/chat/completions")
        return '{"color":"red","count":1}'

    monkeypatch.setattr(llm, "chat", chat)
    assert image_review.test_connection({"vision": {**VISION, "baseUrl": full}})["ok"] is True
    assert seen["url"] == full


def test_test_error_message_maps_status_codes_without_leaking():
    def status_error(code):
        request = httpx.Request("POST", "https://api.siliconflow.cn/v1/chat/completions")
        return httpx.HTTPStatusError("boom", request=request, response=httpx.Response(code, request=request))

    assert "404" in image_review.test_error_message(status_error(404))
    assert "API Key" in image_review.test_error_message(status_error(401))
    assert "429" in image_review.test_error_message(status_error(429))
    # 硅基流动对“模型不存在”返回 400/20012，提示需指向模型 ID
    assert "模型 ID" in image_review.test_error_message(status_error(400))
    # 提示里不得出现请求 URL 与密钥
    for code in (400, 404, 401, 500):
        message = image_review.test_error_message(status_error(code))
        assert "siliconflow" not in message and "Bearer" not in message
    # 正式审查路径仍使用不暴露细节的 safe_error，两者互不影响
    assert "credentials" in image_review.safe_error(status_error(404))


def test_api_report_images_status_settings_and_legacy_regression(monkeypatch):
    with TestClient(app) as client:
        old = {"llm": {"provider": "OpenAI", "apiKey": "", "baseUrl": "", "model": ""}, "scanner": db.DEFAULT_SETTINGS["scanner"]}
        assert client.put("/api/settings", json=old).status_code == 200
        settings = client.get("/api/settings").json()
        # vision 段落是"激活配置的展开视图"，核心四项与默认值一致（另含 profileId/timeout/retries）
        for key, value in db.DEFAULT_SETTINGS["vision"].items():
            assert settings["vision"][key] == value
        response = client.post("/api/scans/images", files=[("files", ("a.png", png(), "image/png"))])
        task_id = response.json()["id"]
        rec = wait(task_id)
        detail = client.get(f"/api/reports/{task_id}").json()
        assert detail["task"]["type"] == "images"
        product = detail["products"][0]
        assert client.get(f'/api/products/{product["id"]}/images/0.png').status_code == 200
        assert client.get(f"/api/scans/{task_id}/status").json()["coverage"] == rec["task"]["coverage"]
        assert client.get("/api/reports").json()[0]["coverage"] == rec["task"]["coverage"]
        assert client.get(f"/api/reports/{task_id}/html").status_code == 200
        assert client.post("/api/review", json={"text": "A regular cotton shirt"}).status_code == 200
        monkeypatch.setattr(engine, "_launch", lambda *a: None)
        assert client.post("/api/scans/exact", json={"target": "https://example.com/item"}).json()["type"] == "exact"
        assert client.post("/api/scans/search", json={"platform": "Amazon", "keyword": "cotton"}).json()["type"] == "search"
        # 旧类型报告保持原有行为（不做图片任务特有的覆盖推断）
        exact = db.list_records()[1]
        data = report.build_report_data(exact["task"], exact["productList"], [], settings)
        assert "image_evidence" not in data
        assert data["overall"]["level"] == "PASS"
