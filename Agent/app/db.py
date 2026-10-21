"""SQLite 数据层。按 UI 既有记录形状存储：{task, productList, findingList}。"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from typing import Any

from .config import DB_PATH

_lock = threading.RLock()
_conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
_conn.row_factory = sqlite3.Row
with _lock:
    _conn.executescript(
        """
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY,
            data TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS products (
            id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL,
            data TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS findings (
            id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL,
            product_id TEXT,
            data TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            data TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS token_usage (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts INTEGER NOT NULL,
            model TEXT NOT NULL,
            kind TEXT NOT NULL,
            source TEXT NOT NULL,
            prompt_tokens INTEGER NOT NULL DEFAULT 0,
            completion_tokens INTEGER NOT NULL DEFAULT 0,
            total_tokens INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_products_task ON products(task_id);
        CREATE INDEX IF NOT EXISTS idx_findings_task ON findings(task_id);
        CREATE INDEX IF NOT EXISTS idx_token_usage_ts ON token_usage(ts);
        """
    )
    _conn.commit()


def uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:5].upper()}"


def now_ms() -> int:
    return int(time.time() * 1000)


def _dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _load(raw: str) -> Any:
    return json.loads(raw)


# ---------------- tasks / records ----------------

def save_record(task: dict, products: list[dict], findings: list[dict]) -> None:
    """整体写一次扫描记录（覆盖式）。"""
    with _lock:
        _conn.execute("INSERT OR REPLACE INTO tasks (id, data) VALUES (?, ?)", (task["id"], _dump(task)))
        _conn.execute("DELETE FROM products WHERE task_id = ?", (task["id"],))
        _conn.executemany(
            "INSERT OR REPLACE INTO products (id, task_id, data) VALUES (?, ?, ?)",
            [(p["id"], task["id"], _dump(p)) for p in products],
        )
        _conn.execute("DELETE FROM findings WHERE task_id = ?", (task["id"],))
        _conn.executemany(
            "INSERT OR REPLACE INTO findings (id, task_id, product_id, data) VALUES (?, ?, ?, ?)",
            [(f["id"], task["id"], f.get("productId"), _dump(f)) for f in findings],
        )
        _conn.commit()


def save_task(task: dict) -> None:
    with _lock:
        _conn.execute("INSERT OR REPLACE INTO tasks (id, data) VALUES (?, ?)", (task["id"], _dump(task)))
        _conn.commit()


def save_product(task_id: str, product: dict) -> None:
    with _lock:
        _conn.execute(
            "INSERT OR REPLACE INTO products (id, task_id, data) VALUES (?, ?, ?)",
            (product["id"], task_id, _dump(product)),
        )
        _conn.commit()


def add_findings(task_id: str, findings: list[dict]) -> None:
    if not findings:
        return
    with _lock:
        _conn.executemany(
            "INSERT OR REPLACE INTO findings (id, task_id, product_id, data) VALUES (?, ?, ?, ?)",
            [(f["id"], task_id, f.get("productId"), _dump(f)) for f in findings],
        )
        _conn.commit()


def clear_findings(task_id: str) -> None:
    with _lock:
        _conn.execute("DELETE FROM findings WHERE task_id = ?", (task_id,))
        _conn.commit()


def save_image_progress(task: dict, product: dict, findings: list[dict], stop=None) -> bool:
    """Atomic image checkpoint; deleted/stopped tasks can never be recreated.

    The existence/status check shares the deletion transaction lock. Unlike legacy
    upserts, every image worker write is gated here, including final/error writes.
    """
    with _lock:
        row = _conn.execute("SELECT data FROM tasks WHERE id = ?", (task["id"],)).fetchone()
        if not row or _load(row["data"]).get("status") != "running" or (stop is not None and stop.is_set()):
            return False
        save_record(task, [product], findings)
        return True


def stop_image_task(task_id: str, event=None) -> dict | None:
    with _lock:
        if event is not None:
            event.set()
        rec = get_record(task_id)
        if not rec:
            return None
        task = rec["task"]
        if task["status"] == "running":
            task.update(status="stopped", finishedAt=now_ms(), currentStage=None)
            task.setdefault("coverage", {})["complete"] = False
            for stage in task.get("stages") or []:
                if stage["status"] == "running":
                    stage["status"] = "pending"
            for product in rec["productList"]:
                if product["status"] == "scanning":
                    product["status"] = "pending"
            save_record(task, rec["productList"], rec["findingList"])
        return task


def get_record(task_id: str) -> dict | None:
    with _lock:
        row = _conn.execute("SELECT data FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if not row:
            return None
        products = _conn.execute(
            "SELECT data FROM products WHERE task_id = ?", (task_id,)
        ).fetchall()
        findings = _conn.execute(
            "SELECT data FROM findings WHERE task_id = ?", (task_id,)
        ).fetchall()
    return {
        "task": _load(row["data"]),
        "productList": [_load(p["data"]) for p in products],
        "findingList": [_load(f["data"]) for f in findings],
    }


def list_records() -> list[dict]:
    with _lock:
        tasks = _conn.execute("SELECT id, data FROM tasks").fetchall()
    records = []
    for row in tasks:
        rec = get_record(row["id"])
        if rec:
            records.append(rec)
    # 最新创建在前
    records.sort(key=lambda r: r["task"].get("createdAt") or 0, reverse=True)
    return records


def delete_record(task_id: str) -> bool:
    with _lock:
        cur = _conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        _conn.execute("DELETE FROM products WHERE task_id = ?", (task_id,))
        _conn.execute("DELETE FROM findings WHERE task_id = ?", (task_id,))
        _conn.commit()
        return cur.rowcount > 0


def find_product(product_id: str) -> tuple[dict, dict] | None:
    """返回 (product, task)。"""
    with _lock:
        row = _conn.execute("SELECT task_id, data FROM products WHERE id = ?", (product_id,)).fetchone()
        if not row:
            return None
        trow = _conn.execute("SELECT data FROM tasks WHERE id = ?", (row["task_id"],)).fetchone()
    return (_load(row["data"]), _load(trow["data"]) if trow else {})


def product_findings(product_id: str) -> list[dict]:
    with _lock:
        rows = _conn.execute("SELECT data FROM findings WHERE product_id = ?", (product_id,)).fetchall()
    return [_load(r["data"]) for r in rows]


def find_finding(finding_id: str) -> dict | None:
    with _lock:
        row = _conn.execute("SELECT data FROM findings WHERE id = ?", (finding_id,)).fetchone()
    return _load(row["data"]) if row else None


# ---------------- token 用量计量 ----------------

def record_token_usage(model: str, kind: str, source: str,
                       prompt_tokens: int, completion_tokens: int, total_tokens: int) -> None:
    """记录一次模型调用的 token 消耗。计量失败绝不抛出，以免影响审查流水线。"""
    with _lock:
        _conn.execute(
            "INSERT INTO token_usage (ts, model, kind, source, prompt_tokens, completion_tokens, total_tokens)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (now_ms(), model or "unknown", kind, source,
             int(prompt_tokens or 0), int(completion_tokens or 0), int(total_tokens or 0)),
        )
        _conn.commit()


def token_usage_since(since_ms: int) -> list[dict]:
    """返回 since_ms 以来的全部计量记录（按时间升序）。"""
    with _lock:
        rows = _conn.execute(
            "SELECT ts, model, kind, source, prompt_tokens, completion_tokens, total_tokens"
            " FROM token_usage WHERE ts >= ? ORDER BY ts ASC",
            (since_ms,),
        ).fetchall()
    return [dict(r) for r in rows]


# ---------------- settings ----------------

DEFAULT_SETTINGS = {
    "llm": {"provider": "OpenAI", "apiKey": "", "baseUrl": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
    "vision": {"provider": "OpenAI-compatible", "apiKey": "", "baseUrl": "", "model": ""},
    "ocr": {"provider": "Built-in RapidOCR", "apiKey": "", "baseUrl": "", "model": "ch_PP-OCRv4"},
    "agent": {"endpoint": "http://agent:8000", "apiKey": "", "status": "unknown"},
    "scanner": {"timeout": 30000, "retryCount": 3, "concurrentTasks": 4, "requestDelay": 500},
}


def get_settings() -> dict:
    from .config import ENV_LLM, ENV_VISION

    with _lock:
        row = _conn.execute("SELECT data FROM settings WHERE id = 1").fetchone()
    if row:
        # 用户在 UI 中显式保存过：环境变量只补齐空字段，绝不覆盖用户的选择
        settings = _load(row["data"])
        vision = settings.setdefault("vision", {})
        for key, val in DEFAULT_SETTINGS["vision"].items():
            vision.setdefault(key, val)
        for key, val in ENV_VISION.items():
            if val and not vision.get(key):
                vision[key] = val
        for key, val in ENV_LLM.items():
            if val and not settings.get("llm", {}).get(key):
                settings.setdefault("llm", {})[key] = val
        return settings
    # 从未保存过设置：环境变量覆盖默认值（README 文档化的 docker 启动方式）
    settings = json.loads(json.dumps(DEFAULT_SETTINGS))
    for key, val in ENV_VISION.items():
        if val:
            settings["vision"][key] = val
    for key, val in ENV_LLM.items():
        if val:
            settings["llm"][key] = val
    return settings


def save_settings(settings: dict) -> dict:
    with _lock:
        _conn.execute("INSERT OR REPLACE INTO settings (id, data) VALUES (1, ?)", (_dump(settings),))
        _conn.commit()
    return settings
