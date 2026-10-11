from __future__ import annotations

import io
import time

from fastapi.testclient import TestClient
from PIL import Image

from app.main import app
from app import db, engine
from app.pipeline import image_review, llm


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
    # A restarted service fences running records without deleting uploaded evidence.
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
