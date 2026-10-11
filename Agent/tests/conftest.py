"""All tests use disposable SQLite/images and mocked providers; never user APIs."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

# Set before importing the app: importing db must never touch a deployed DB.
_TEST_DATA = tempfile.TemporaryDirectory(prefix="compliance-images-tests-")
os.environ["AGENT_DATA_DIR"] = _TEST_DATA.name
for name in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "VISION_API_KEY", "VISION_BASE_URL", "VISION_MODEL", "VISION_PROVIDER"):
    os.environ.pop(name, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import db, engine
from app.config import IMAGES_DIR
from app.pipeline import llm, ocr


@pytest.fixture(scope="session", autouse=True)
def close_test_database():
    yield
    db._conn.close()
    _TEST_DATA.cleanup()


@pytest.fixture(autouse=True)
def isolated_state(monkeypatch):
    import shutil

    # Fail any accidental network path. Tests explicitly replace these seams.
    def no_network(*args, **kwargs):
        raise AssertionError("External APIs are forbidden in tests")

    monkeypatch.setattr(llm, "chat", no_network)
    monkeypatch.setattr(ocr, "ocr_image", lambda blob, iid: {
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
