"""SQLite 数据层。按 UI 既有记录形状存储：{task, productList, findingList}。"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from typing import Any

from .config import DB_PATH
from . import crypto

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
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            status TEXT NOT NULL DEFAULT 'active',
            created_at INTEGER NOT NULL,
            last_login_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            csrf TEXT NOT NULL,
            expires_at INTEGER NOT NULL,
            ip TEXT NOT NULL DEFAULT '',
            user_agent TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS user_settings (
            user_id TEXT PRIMARY KEY,
            data TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts INTEGER NOT NULL,
            actor_id TEXT,
            action TEXT NOT NULL,
            target TEXT NOT NULL DEFAULT '',
            detail TEXT NOT NULL DEFAULT '',
            ip TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS api_tokens (
            id TEXT PRIMARY KEY,
            token_hash TEXT NOT NULL UNIQUE,
            user_id TEXT NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            created_at INTEGER NOT NULL,
            last_used_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS dashboard_layouts (
            user_id TEXT PRIMARY KEY,
            layout TEXT NOT NULL,
            updated_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS reviews (
            finding_id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL,
            owner_id TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            conclusion TEXT NOT NULL DEFAULT '',
            labels TEXT NOT NULL DEFAULT '[]',
            note TEXT NOT NULL DEFAULT '',
            reviewer TEXT NOT NULL DEFAULT '',
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL,
            history TEXT NOT NULL DEFAULT '[]'
        );
        CREATE TABLE IF NOT EXISTS review_library (
            id TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            platform TEXT NOT NULL,
            kind TEXT NOT NULL,
            content TEXT NOT NULL,
            meta TEXT NOT NULL DEFAULT '{}',
            source_id TEXT,
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS knowledge_bases (
            id TEXT PRIMARY KEY,
            owner_id TEXT,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            scope TEXT NOT NULL DEFAULT 'personal',
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS kb_documents (
            id TEXT PRIMARY KEY,
            kb_id TEXT NOT NULL,
            owner_id TEXT,
            filename TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT '',
            market TEXT NOT NULL DEFAULT '',
            language TEXT NOT NULL DEFAULT '',
            publish_date TEXT NOT NULL DEFAULT '',
            effective_date TEXT NOT NULL DEFAULT '',
            source_url TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending',
            error TEXT NOT NULL DEFAULT '',
            chunk_count INTEGER NOT NULL DEFAULT 0,
            flagged_outdated INTEGER NOT NULL DEFAULT 0,
            content TEXT NOT NULL DEFAULT '',
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL,
            last_indexed_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS kb_chunks (
            id TEXT PRIMARY KEY,
            doc_id TEXT NOT NULL,
            kb_id TEXT NOT NULL,
            owner_id TEXT,
            seq INTEGER NOT NULL,
            heading TEXT NOT NULL DEFAULT '',
            text TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS llm_rules (
            id TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            priority INTEGER NOT NULL DEFAULT 100,
            enabled INTEGER NOT NULL DEFAULT 1,
            platforms TEXT NOT NULL DEFAULT '[]',
            markets TEXT NOT NULL DEFAULT '[]',
            categories TEXT NOT NULL DEFAULT '[]',
            languages TEXT NOT NULL DEFAULT '[]',
            kb_ids TEXT NOT NULL DEFAULT '[]',
            prompt_hint TEXT NOT NULL DEFAULT '',
            version INTEGER NOT NULL DEFAULT 1,
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_products_task ON products(task_id);
        CREATE INDEX IF NOT EXISTS idx_findings_task ON findings(task_id);
        CREATE INDEX IF NOT EXISTS idx_token_usage_ts ON token_usage(ts);
        CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
        CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts);
        CREATE INDEX IF NOT EXISTS idx_reviews_owner ON reviews(owner_id, status);
        CREATE INDEX IF NOT EXISTS idx_review_library_lookup ON review_library(owner_id, platform, kind, created_at);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_review_library_source ON review_library(owner_id, source_id)
            WHERE source_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_kb_docs_kb ON kb_documents(kb_id);
        CREATE INDEX IF NOT EXISTS idx_kb_chunks_doc ON kb_chunks(doc_id);
        CREATE INDEX IF NOT EXISTS idx_kb_chunks_owner ON kb_chunks(owner_id);
        """
    )
    # 惰性加列：存量库升级时给 tasks / token_usage 补 owner_id（不丢数据）
    for table in ("tasks", "token_usage"):
        cols = {row[1] for row in _conn.execute(f"PRAGMA table_info({table})")}
        if "owner_id" not in cols:
            _conn.execute(f"ALTER TABLE {table} ADD COLUMN owner_id TEXT")
    # 惰性加列：token_usage 补模型运行质量指标（Improvement.md 2.7）
    tu_cols = {row[1] for row in _conn.execute("PRAGMA table_info(token_usage)")}
    for col, ddl in (("latency_ms", "INTEGER NOT NULL DEFAULT 0"),
                     ("status", "TEXT NOT NULL DEFAULT 'ok'"),
                     ("error_kind", "TEXT NOT NULL DEFAULT ''"),
                     ("attempts", "INTEGER NOT NULL DEFAULT 1")):
        if col not in tu_cols:
            _conn.execute(f"ALTER TABLE token_usage ADD COLUMN {col} {ddl}")
    # 惰性加列：users 补二次验证（2FA）字段（TOTP 密钥加密存储，恢复码只存哈希）
    usr_cols = {row[1] for row in _conn.execute("PRAGMA table_info(users)")}
    for col, ddl in (("totp_secret", "TEXT NOT NULL DEFAULT ''"),
                     ("two_factor_enabled", "INTEGER NOT NULL DEFAULT 0"),
                     ("recovery_codes", "TEXT NOT NULL DEFAULT ''")):
        if col not in usr_cols:
            _conn.execute(f"ALTER TABLE users ADD COLUMN {col} {ddl}")
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_owner ON tasks(owner_id)")
    _conn.commit()


def uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:5].upper()}"


def now_ms() -> int:
    return int(time.time() * 1000)


def _dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _load(raw: str) -> Any:
    return json.loads(raw)


def _map_secret_fields(obj: Any, fn) -> Any:
    """递归遍历设置结构，对键名 apiKey 的字符串字段做加密/解密变换。"""
    if isinstance(obj, dict):
        return {k: (fn(v) if k == "apiKey" and isinstance(v, str) else _map_secret_fields(v, fn))
                for k, v in obj.items()}
    if isinstance(obj, list):
        return [_map_secret_fields(v, fn) for v in obj]
    return obj


# ---------------- tasks / records ----------------

def save_record(task: dict, products: list[dict], findings: list[dict]) -> None:
    """整体写一次扫描记录（覆盖式）。"""
    with _lock:
        _conn.execute(
            "INSERT OR REPLACE INTO tasks (id, data, owner_id) VALUES (?, ?, ?)",
            (task["id"], _dump(task), task.get("ownerId")),
        )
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
        _conn.execute(
            "INSERT OR REPLACE INTO tasks (id, data, owner_id) VALUES (?, ?, ?)",
            (task["id"], _dump(task), task.get("ownerId")),
        )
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


def save_unified_progress(task: dict, products: list[dict], findings: list[dict], stop=None) -> bool:
    """统一扫描任务的原子检查点（多商品、多来源 findings）。

    与 save_image_progress 同一守卫语义：任务被删除或不再 running、或已收到停止信号时
    绝不再写回，避免远端调用收尾时复活已删任务。
    """
    with _lock:
        row = _conn.execute("SELECT data FROM tasks WHERE id = ?", (task["id"],)).fetchone()
        if not row or _load(row["data"]).get("status") != "running" or (stop is not None and stop.is_set()):
            return False
        save_record(task, products, findings)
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
            # 统一扫描首次 checkpoint 前 coverage 仍是 None，不能 setdefault 后直接下标
            coverage = task.get("coverage")
            if not isinstance(coverage, dict):
                coverage = task["coverage"] = {}
            coverage["complete"] = False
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


def list_records(owner_id: str | None = None) -> list[dict]:
    with _lock:
        if owner_id:
            tasks = _conn.execute("SELECT id, data FROM tasks WHERE owner_id = ?", (owner_id,)).fetchall()
        else:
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


def find_finding_with_task(finding_id: str) -> tuple[dict, str] | None:
    """返回 (finding, task_id)；finding JSON 本身不含 taskId，归属校验必须用本函数。"""
    with _lock:
        row = _conn.execute("SELECT task_id, data FROM findings WHERE id = ?", (finding_id,)).fetchone()
    return (_load(row["data"]), row["task_id"]) if row else None


def get_task(task_id: str) -> dict | None:
    """只取任务 JSON（不含产品/发现），用于读取平台等轻量字段。"""
    with _lock:
        row = _conn.execute("SELECT data FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return _load(row["data"]) if row else None


# ---------------- token 用量计量 ----------------

def record_token_usage(model: str, kind: str, source: str,
                       prompt_tokens: int, completion_tokens: int, total_tokens: int,
                       owner_id: str | None = None, latency_ms: int = 0,
                       status: str = "ok", error_kind: str = "", attempts: int = 1) -> None:
    """记录一次模型调用的结果。成功行带 token 数；失败行 token 为 0、status='error'，
    供 AI 模型运行指标（成功率 / 延迟 / 错误分类）统计。计量失败绝不抛出。"""
    with _lock:
        _conn.execute(
            "INSERT INTO token_usage (ts, model, kind, source, prompt_tokens, completion_tokens, total_tokens,"
            " owner_id, latency_ms, status, error_kind, attempts)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (now_ms(), model or "unknown", kind, source,
             int(prompt_tokens or 0), int(completion_tokens or 0), int(total_tokens or 0), owner_id,
             int(latency_ms or 0), status, (error_kind or "")[:40], max(1, int(attempts or 1))),
        )
        _conn.commit()


def token_usage_since(since_ms: int, owner_id: str | None = None) -> list[dict]:
    """返回 since_ms 以来的全部计量记录（按时间升序）。"""
    # 列名白名单（硬编码常量，绝不来自外部输入）
    cols = ("ts, model, kind, source, prompt_tokens, completion_tokens, total_tokens,"
            " latency_ms, status, error_kind, attempts")
    with _lock:
        if owner_id:
            rows = _conn.execute(
                "SELECT " + cols + " FROM token_usage WHERE ts >= ? AND owner_id = ? ORDER BY ts ASC",
                (since_ms, owner_id),
            ).fetchall()
        else:
            rows = _conn.execute(
                "SELECT " + cols + " FROM token_usage WHERE ts >= ? ORDER BY ts ASC",
                (since_ms,),
            ).fetchall()
    return [dict(r) for r in rows]


# ---------------- 仪表盘布局（按用户隔离，Improvement.md 2.1） ----------------

def get_dashboard_layout(user_id: str) -> dict | None:
    with _lock:
        row = _conn.execute("SELECT layout FROM dashboard_layouts WHERE user_id = ?", (user_id,)).fetchone()
    return _load(row["layout"]) if row else None


def save_dashboard_layout(user_id: str, layout: dict) -> None:
    with _lock:
        _conn.execute(
            "INSERT OR REPLACE INTO dashboard_layouts (user_id, layout, updated_at) VALUES (?, ?, ?)",
            (user_id, _dump(layout), now_ms()),
        )
        _conn.commit()


def delete_dashboard_layout(user_id: str) -> None:
    with _lock:
        _conn.execute("DELETE FROM dashboard_layouts WHERE user_id = ?", (user_id,))
        _conn.commit()


# ---------------- 人工复核（Improvement.md §3） ----------------
# 复核记录独立于 finding 存储：原始 AI 判断永不覆盖，历史留在 history JSON。

# 复核结论状态机（Improvement.md 3.2/3.3）：
#   pending        待复核（默认）
#   confirmed      确认风险
#   dismissed      误报
#   needs_evidence 需要补充证据
#   uncertain      暂无法判断
#   fixed          已处理（风险已消除）
# 流转不做硬限制（允许重新打开），但每次变化都写入 history 留痕。
REVIEW_STATUSES = ("pending", "confirmed", "dismissed", "needs_evidence", "uncertain", "fixed")


def upsert_review(finding_id: str, task_id: str, owner_id: str | None, *,
                  status: str, conclusion: str = "", labels: list | None = None,
                  note: str = "", reviewer: str = "") -> dict:
    """写入/更新复核结论。历史条目保留"修改前"快照，保证可追溯。"""
    now = now_ms()
    with _lock:
        old = _conn.execute("SELECT * FROM reviews WHERE finding_id = ?", (finding_id,)).fetchone()
        history = _load(old["history"]) if old else []
        if old:
            history.append({
                "ts": now, "reviewer": reviewer, "action": "update",
                "from": {"status": old["status"], "conclusion": old["conclusion"],
                          "labels": _load(old["labels"]), "note": old["note"]},
            })
        else:
            history.append({"ts": now, "reviewer": reviewer, "action": "create",
                            "from": None})
        history = history[-100:]
        _conn.execute(
            "INSERT OR REPLACE INTO reviews (finding_id, task_id, owner_id, status, conclusion, labels,"
            " note, reviewer, created_at, updated_at, history) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (finding_id, task_id, owner_id, status, (conclusion or "")[:2000],
             _dump([str(x)[:40] for x in (labels or [])][:20]), (note or "")[:2000],
             (reviewer or "")[:80], old["created_at"] if old else now, now, _dump(history)),
        )
        _conn.commit()
    return get_review(finding_id)


def _review_from_row(row: Any) -> dict:
    return {
        "findingId": row["finding_id"], "taskId": row["task_id"], "ownerId": row["owner_id"],
        "status": row["status"], "conclusion": row["conclusion"], "labels": _load(row["labels"]),
        "note": row["note"], "reviewer": row["reviewer"],
        "createdAt": row["created_at"], "updatedAt": row["updated_at"],
        "history": _load(row["history"]),
    }


def get_review(finding_id: str) -> dict | None:
    with _lock:
        row = _conn.execute("SELECT * FROM reviews WHERE finding_id = ?", (finding_id,)).fetchone()
    return _review_from_row(row) if row else None


def list_reviews(owner_id: str, status: str | None = None, limit: int = 500) -> list[dict]:
    with _lock:
        if status:
            rows = _conn.execute(
                "SELECT * FROM reviews WHERE owner_id = ? AND status = ? ORDER BY updated_at DESC LIMIT ?",
                (owner_id, status, limit),
            ).fetchall()
        else:
            rows = _conn.execute(
                "SELECT * FROM reviews WHERE owner_id = ? ORDER BY updated_at DESC LIMIT ?",
                (owner_id, limit),
            ).fetchall()
    return [_review_from_row(r) for r in rows]


def count_reviews_by_status(owner_id: str) -> dict:
    with _lock:
        rows = _conn.execute(
            "SELECT status, COUNT(*) AS n FROM reviews WHERE owner_id = ? GROUP BY status", (owner_id,)
        ).fetchall()
    return {r["status"]: int(r["n"]) for r in rows}


# ---------------- 复核库（按平台沉淀复核结论 → 归纳/优化提示词） ----------------

def _review_library_from_row(row: Any) -> dict:
    return {
        "id": row["id"], "ownerId": row["owner_id"], "platform": row["platform"],
        "kind": row["kind"], "content": row["content"], "meta": _load(row["meta"]),
        "sourceId": row["source_id"], "createdAt": row["created_at"],
    }


def get_review_library_entry(entry_id: str) -> dict | None:
    with _lock:
        row = _conn.execute("SELECT * FROM review_library WHERE id = ?", (entry_id,)).fetchone()
    return _review_library_from_row(row) if row else None


def upsert_induction_entry(owner_id: str, platform: str, source_id: str, content: str,
                           meta: dict | None = None) -> dict:
    """一条复核结论对应一条归纳记录：同一 finding 重新复核时覆盖原记录，不重复堆积。"""
    now = now_ms()
    with _lock:
        row = _conn.execute(
            "SELECT id FROM review_library WHERE owner_id = ? AND source_id = ?",
            (owner_id, source_id),
        ).fetchone()
        if row:
            entry_id = row["id"]
            _conn.execute(
                "UPDATE review_library SET platform = ?, content = ?, meta = ? WHERE id = ?",
                (platform[:40], content[:600], _dump(meta or {}), entry_id),
            )
        else:
            entry_id = uid("RLB")
            _conn.execute(
                "INSERT INTO review_library (id, owner_id, platform, kind, content, meta, source_id, created_at)"
                " VALUES (?, ?, ?, 'induction', ?, ?, ?, ?)",
                (entry_id, owner_id, platform[:40], content[:600], _dump(meta or {}), source_id, now),
            )
        _conn.commit()
    return get_review_library_entry(entry_id)


def add_optimization_entry(owner_id: str, platform: str, content: str, meta: dict | None = None) -> dict:
    now = now_ms()
    entry_id = uid("RLB")
    with _lock:
        _conn.execute(
            "INSERT INTO review_library (id, owner_id, platform, kind, content, meta, source_id, created_at)"
            " VALUES (?, ?, ?, 'optimization', ?, ?, NULL, ?)",
            (entry_id, owner_id, platform[:40], content[:600], _dump(meta or {}), now),
        )
        _conn.commit()
    return get_review_library_entry(entry_id)


def list_review_library(owner_id: str, platform: str | None = None, kind: str | None = None,
                        limit: int = 200) -> list[dict]:
    sql = "SELECT * FROM review_library WHERE owner_id = ?"
    params: list[Any] = [owner_id]
    if platform:
        sql += " AND platform = ?"
        params.append(platform)
    if kind:
        sql += " AND kind = ?"
        params.append(kind)
    sql += " ORDER BY created_at ASC, id ASC LIMIT ?"
    params.append(max(1, int(limit)))
    with _lock:
        rows = _conn.execute(sql, params).fetchall()
    return [_review_library_from_row(r) for r in rows]


def count_review_library(owner_id: str, platform: str, kind: str) -> int:
    with _lock:
        row = _conn.execute(
            "SELECT COUNT(*) AS n FROM review_library WHERE owner_id = ? AND platform = ? AND kind = ?",
            (owner_id, platform, kind),
        ).fetchone()
    return int(row["n"] or 0)


def oldest_induction_entries(owner_id: str, platform: str, limit: int = 10) -> list[dict]:
    return list_review_library(owner_id, platform=platform, kind="induction", limit=limit)


def delete_review_library_entries(entry_ids: list[str]) -> int:
    if not entry_ids:
        return 0
    placeholders = ",".join("?" for _ in entry_ids)
    with _lock:
        cur = _conn.execute(f"DELETE FROM review_library WHERE id IN ({placeholders})", entry_ids)
        _conn.commit()
        return cur.rowcount


def delete_review_library_entry(entry_id: str, owner_id: str) -> bool:
    with _lock:
        cur = _conn.execute(
            "DELETE FROM review_library WHERE id = ? AND owner_id = ?", (entry_id, owner_id))
        _conn.commit()
        return cur.rowcount > 0


def delete_induction_by_source(owner_id: str, source_id: str) -> None:
    with _lock:
        _conn.execute(
            "DELETE FROM review_library WHERE owner_id = ? AND source_id = ?", (owner_id, source_id))
        _conn.commit()


def review_library_summary(owner_id: str) -> dict:
    """{platform: {"induction": n, "optimization": n}}，只返回有数据的平台。"""
    with _lock:
        rows = _conn.execute(
            "SELECT platform, kind, COUNT(*) AS n FROM review_library WHERE owner_id = ?"
            " GROUP BY platform, kind", (owner_id,)
        ).fetchall()
    out: dict[str, dict[str, int]] = {}
    for r in rows:
        bucket = out.setdefault(r["platform"], {"induction": 0, "optimization": 0})
        if r["kind"] in bucket:
            bucket[r["kind"]] = int(r["n"])
    return out


# ---------------- settings ----------------

DEFAULT_SETTINGS = {
    "llm": {"provider": "OpenAI", "apiKey": "", "baseUrl": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
    "vision": {"provider": "OpenAI-compatible", "apiKey": "", "baseUrl": "", "model": ""},
    "ocr": {"provider": "Built-in RapidOCR", "apiKey": "", "baseUrl": "", "model": "ch_PP-OCRv4"},
    "agent": {"endpoint": "http://agent:8000", "apiKey": "", "status": "unknown"},
    "scanner": {
        "timeout": 30000, "retryCount": 3, "concurrentTasks": 4, "requestDelay": 500,
        # 每页最多保留多少张不重复商品图（图片审查耗时与数量成正比；解析器上限 40）
        "maxImages": 24,
        # 图片排除规则（每行一条，大小写不敏感的子串匹配）：
        # URL 规则在下载前生效，用于平台自身的 UI/图标素材；文本关键词在 OCR 后生效，
        # 用于标准标签（能效标识等）——排除的图片仍保留在证据中，但不送模型审查。
        "excludeUrlPatterns": "alicdn.com/tps/\nassets.alicdn.com\n/s.gif\niconfont",
        "excludeTextKeywords": "中国能效标识\n能效标识\nCHINA ENERGY LABEL\nENERGY LABEL",
    },
    # 多配置模型池：同一类型可保存多条配置，由优先级轮询并支持故障转移（见 pipeline/model_pool.py）
    "modelPool": {"enabled": False},
}

# 支持多配置的模型段落。llm/vision/ocr 三个扁平字段保留为"当前激活配置"的展开视图，
# 消费方（llm.chat / image_review / review）的调用签名因此完全不变。
PROFILE_SECTIONS = ("llm", "vision", "ocr")

# 各段落的运行参数默认值（timeout 秒 / retries 次）
PROFILE_DEFAULTS = {
    "llm": {"timeout": 120, "retries": 2},
    "vision": {"timeout": 45, "retries": 0},
    "ocr": {"timeout": 60, "retries": 1},
}


def _profile_from_flat(section: str, cfg: dict) -> dict:
    """把旧的单配置扁平字段升格为一条 profile。"""
    base = DEFAULT_SETTINGS.get(section, {})
    merged = {**base, **(cfg or {})}
    defaults = PROFILE_DEFAULTS[section]
    retries = merged.get("retries")
    return {
        "id": uid("PRF"),
        "name": str(merged.get("model") or merged.get("provider") or section),
        "provider": str(merged.get("provider") or ""),
        "apiKey": str(merged.get("apiKey") or ""),
        "baseUrl": str(merged.get("baseUrl") or ""),
        "model": str(merged.get("model") or ""),
        "timeout": int(merged.get("timeout") or defaults["timeout"]),
        "retries": int(defaults["retries"] if retries is None else retries),
        "priority": int(merged.get("priority") or 0),
        "enabled": bool(merged.get("enabled", True)),
    }


def _normalize_profile(section: str, entry: dict) -> dict:
    """补齐单条 profile 的缺失字段并做类型收敛（前端/旧数据都可能缺字段）。"""
    defaults = PROFILE_DEFAULTS[section]
    retries = entry.get("retries")
    return {
        "id": str(entry.get("id")),
        "name": str(entry.get("name") or entry.get("model") or entry.get("provider") or section),
        "provider": str(entry.get("provider") or ""),
        "apiKey": str(entry.get("apiKey") or ""),
        "baseUrl": str(entry.get("baseUrl") or ""),
        "model": str(entry.get("model") or ""),
        "timeout": int(entry.get("timeout") or defaults["timeout"]),
        "retries": int(defaults["retries"] if retries is None else retries),
        "priority": int(entry.get("priority") or 0),
        "enabled": bool(entry.get("enabled", True)),
    }


def _normalize_profiles(settings: dict) -> None:
    """保证 llmProfiles / activeProfile / modelPool 结构完整；缺 profile 时由扁平字段迁移。"""
    profiles = settings.get("llmProfiles")
    profiles = profiles if isinstance(profiles, dict) else {}
    active = settings.get("activeProfile")
    active = active if isinstance(active, dict) else {}
    for section in PROFILE_SECTIONS:
        entries = profiles.get(section)
        entries = [e for e in entries if isinstance(e, dict) and e.get("id")] if isinstance(entries, list) else []
        entries = [_normalize_profile(section, e) for e in entries]
        if not entries:
            entries = [_profile_from_flat(section, settings.get(section) or {})]
        if active.get(section) not in {e["id"] for e in entries}:
            active[section] = entries[0]["id"]
        profiles[section] = entries
    settings["llmProfiles"] = profiles
    settings["activeProfile"] = active
    pool = settings.get("modelPool")
    pool = pool if isinstance(pool, dict) else {}
    settings["modelPool"] = {"enabled": bool(pool.get("enabled"))}


def _apply_active_profile(settings: dict) -> None:
    """把各段激活配置展开回扁平字段（llm / vision / ocr），供既有消费方直接读取。"""
    profiles = settings["llmProfiles"]
    active = settings["activeProfile"]
    for section in PROFILE_SECTIONS:
        chosen = next((p for p in profiles[section] if p["id"] == active.get(section)), profiles[section][0])
        settings[section] = {
            "profileId": chosen["id"],
            "provider": chosen["provider"],
            "apiKey": chosen["apiKey"],
            "baseUrl": chosen["baseUrl"],
            "model": chosen["model"],
            "timeout": chosen["timeout"],
            "retries": chosen["retries"],
        }


def _fill_env_profiles(settings: dict, env_llm: dict, env_vision: dict) -> None:
    """环境变量只补齐空字段，绝不覆盖用户已保存的选择。"""
    target = {"llm": env_llm, "vision": env_vision}
    for section, env in target.items():
        if not env:
            continue
        for profile in settings["llmProfiles"][section]:
            for key, val in env.items():
                if val and not profile.get(key):
                    profile[key] = val


def get_settings(user_id: str | None = None) -> dict:
    """按用户读取设置；user_id 为空时读旧全局行（仅迁移期兼容）。"""
    from .config import ENV_LLM, ENV_VISION

    row = None
    with _lock:
        if user_id:
            row = _conn.execute("SELECT data FROM user_settings WHERE user_id = ?", (user_id,)).fetchone()
        else:
            # 仅无用户上下文（迁移期兼容）才读旧全局行；普通用户绝不可回落到他人配置
            row = _conn.execute("SELECT data FROM settings WHERE id = 1").fetchone()
    if row:
        # 用户在 UI 中显式保存过：环境变量只补齐空字段，绝不覆盖用户的选择
        settings = _map_secret_fields(_load(row["data"]), crypto.decrypt_secret)
        vision = settings.setdefault("vision", {})
        for key, val in DEFAULT_SETTINGS["vision"].items():
            vision.setdefault(key, val)
        # 旧版本保存的 scanner 只有 timeout/retry 等字段：补齐新增项（图片上限、排除规则）
        scanner = settings.setdefault("scanner", {})
        for key, val in DEFAULT_SETTINGS["scanner"].items():
            scanner.setdefault(key, val)
        for key, val in ENV_VISION.items():
            if val and not vision.get(key):
                vision[key] = val
        for key, val in ENV_LLM.items():
            if val and not settings.get("llm", {}).get(key):
                settings.setdefault("llm", {})[key] = val
    else:
        # 从未保存过设置：环境变量覆盖默认值（README 文档化的 docker 启动方式）
        settings = json.loads(json.dumps(DEFAULT_SETTINGS))
        for key, val in ENV_VISION.items():
            if val:
                settings["vision"][key] = val
        for key, val in ENV_LLM.items():
            if val:
                settings["llm"][key] = val
    _normalize_profiles(settings)
    _fill_env_profiles(settings, ENV_LLM, ENV_VISION)
    _apply_active_profile(settings)
    settings["_ownerId"] = user_id
    return settings


def save_settings(settings: dict, user_id: str | None = None) -> dict:
    # _ownerId 是运行时注入的归属标记，绝不落库
    settings = {k: v for k, v in settings.items() if not k.startswith("_")}
    # 结构归一：老客户端（不带 llmProfiles）提交时由扁平字段补出单条配置，避免配置丢失
    _normalize_profiles(settings)
    # 敏感字段（apiKey）静态加密后落库
    encrypted = _map_secret_fields(settings, crypto.encrypt_secret)
    with _lock:
        if user_id:
            _conn.execute(
                "INSERT OR REPLACE INTO user_settings (user_id, data) VALUES (?, ?)",
                (user_id, _dump(encrypted)),
            )
        else:
            _conn.execute("INSERT OR REPLACE INTO settings (id, data) VALUES (1, ?)", (_dump(encrypted),))
        _conn.commit()
    return settings


# ---------------- users / sessions / audit ----------------

def create_user(username: str, password_hash: str, salt: str, role: str = "user") -> dict:
    user = {
        "id": uid("USR"), "username": username, "password_hash": password_hash,
        "salt": salt, "role": role, "status": "active", "created_at": now_ms(), "last_login_at": None,
    }
    with _lock:
        _conn.execute(
            "INSERT INTO users (id, username, password_hash, salt, role, status, created_at, last_login_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (user["id"], username, password_hash, salt, role, "active", user["created_at"], None),
        )
        _conn.commit()
    return user


def _user_from_row(row: Any) -> dict:
    return {
        "id": row["id"], "username": row["username"], "password_hash": row["password_hash"],
        "salt": row["salt"], "role": row["role"], "status": row["status"],
        "created_at": row["created_at"], "last_login_at": row["last_login_at"],
    }


def get_user(user_id: str) -> dict | None:
    with _lock:
        row = _conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _user_from_row(row) if row else None


def get_user_by_name(username: str) -> dict | None:
    with _lock:
        row = _conn.execute("SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,)).fetchone()
    return _user_from_row(row) if row else None


def get_user_2fa(user_id: str) -> dict:
    """读取用户的二次验证字段（密钥/恢复码为敏感信息，不进 _user_from_row）。"""
    with _lock:
        row = _conn.execute(
            "SELECT totp_secret, two_factor_enabled, recovery_codes FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    if not row:
        return {"totp_secret": "", "two_factor_enabled": False, "recovery_codes": ""}
    return {"totp_secret": row["totp_secret"] or "",
            "two_factor_enabled": bool(row["two_factor_enabled"]),
            "recovery_codes": row["recovery_codes"] or ""}


def count_users() -> int:
    with _lock:
        return int(_conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])


def delete_user(user_id: str) -> bool:
    """删除账号及其会话/令牌/个人设置（扫描数据由调用方按策略处理）。"""
    with _lock:
        _conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        _conn.execute("DELETE FROM api_tokens WHERE user_id = ?", (user_id,))
        _conn.execute("DELETE FROM user_settings WHERE user_id = ?", (user_id,))
        cur = _conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        _conn.commit()
        return cur.rowcount > 0


def list_users() -> list[dict]:
    with _lock:
        rows = _conn.execute("SELECT * FROM users ORDER BY created_at ASC").fetchall()
    return [_user_from_row(r) for r in rows]


def update_user(user_id: str, **fields: Any) -> None:
    allowed = {"password_hash", "salt", "role", "status", "last_login_at",
               "totp_secret", "two_factor_enabled", "recovery_codes"}
    sets = [(k, v) for k, v in fields.items() if k in allowed]
    if not sets:
        return
    clause = ", ".join(f"{k} = ?" for k, _ in sets)
    with _lock:
        _conn.execute(f"UPDATE users SET {clause} WHERE id = ?", [v for _, v in sets] + [user_id])
        _conn.commit()


def save_session(session_id: str, user_id: str, csrf: str, expires_at: int, ip: str, user_agent: str) -> None:
    with _lock:
        _conn.execute(
            "INSERT INTO sessions (id, user_id, csrf, expires_at, ip, user_agent) VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, user_id, csrf, expires_at, ip[:64], user_agent[:200]),
        )
        # 顺手清理过期会话，避免表无限增长
        _conn.execute("DELETE FROM sessions WHERE expires_at < ?", (int(time.time()),))
        _conn.commit()


def get_valid_session(session_id: str, now_s: int) -> dict | None:
    with _lock:
        row = _conn.execute(
            "SELECT id, user_id, csrf, expires_at FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
    if not row or row["expires_at"] < now_s:
        return None
    return {"id": row["id"], "user_id": row["user_id"], "csrf": row["csrf"], "expires_at": row["expires_at"]}


def delete_session(session_id: str) -> None:
    with _lock:
        _conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        _conn.commit()


def delete_user_sessions(user_id: str) -> None:
    with _lock:
        _conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        _conn.commit()


# ---------------- API tokens（浏览器扩展等跨站客户端） ----------------

def create_api_token(user_id: str, name: str, token_hash: str) -> dict:
    row = {"id": uid("TOK"), "token_hash": token_hash, "user_id": user_id,
           "name": name[:80], "created_at": now_ms(), "last_used_at": None}
    with _lock:
        _conn.execute(
            "INSERT INTO api_tokens (id, token_hash, user_id, name, created_at, last_used_at) VALUES (?, ?, ?, ?, ?, ?)",
            (row["id"], token_hash, user_id, row["name"], row["created_at"], None),
        )
        _conn.commit()
    return row


def get_user_by_token_hash(token_hash: str) -> dict | None:
    with _lock:
        row = _conn.execute("SELECT id, user_id FROM api_tokens WHERE token_hash = ?", (token_hash,)).fetchone()
        if row:
            _conn.execute("UPDATE api_tokens SET last_used_at = ? WHERE id = ?", (now_ms(), row["id"]))
            _conn.commit()
    return get_user(row["user_id"]) if row else None


def list_api_tokens(user_id: str) -> list[dict]:
    with _lock:
        rows = _conn.execute(
            "SELECT id, name, created_at, last_used_at FROM api_tokens WHERE user_id = ? ORDER BY created_at DESC",
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def delete_api_token(token_id: str, user_id: str) -> bool:
    with _lock:
        cur = _conn.execute("DELETE FROM api_tokens WHERE id = ? AND user_id = ?", (token_id, user_id))
        _conn.commit()
        return cur.rowcount > 0


def add_audit_log(actor_id: str | None, action: str, target: str, detail: Any, ip: str = "") -> None:
    with _lock:
        _conn.execute(
            "INSERT INTO audit_log (ts, actor_id, action, target, detail, ip) VALUES (?, ?, ?, ?, ?, ?)",
            (now_ms(), actor_id, action, target, _dump(detail) if not isinstance(detail, str) else detail, ip),
        )
        _conn.commit()


def list_audit_logs(limit: int = 200, action_prefix: str | None = None) -> list[dict]:
    with _lock:
        if action_prefix:
            rows = _conn.execute(
                "SELECT * FROM audit_log WHERE action LIKE ? ORDER BY ts DESC LIMIT ?",
                (action_prefix + "%", limit),
            ).fetchall()
        else:
            rows = _conn.execute("SELECT * FROM audit_log ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def count_audit_logs() -> int:
    with _lock:
        return int(_conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0])


def task_counts_by_owner() -> dict:
    """每个用户的扫描任务数（管理后台用户列表用）。"""
    with _lock:
        rows = _conn.execute(
            "SELECT owner_id, COUNT(*) AS n FROM tasks WHERE owner_id IS NOT NULL GROUP BY owner_id"
        ).fetchall()
    return {r["owner_id"]: int(r["n"]) for r in rows}


# ---------------- 存量数据迁移（多用户升级） ----------------

def migrate_legacy_to_user(user_id: str) -> dict:
    """把升级前的无主数据（tasks/token_usage）与全局设置归属到首个管理员。"""
    with _lock:
        t = _conn.execute("UPDATE tasks SET owner_id = ? WHERE owner_id IS NULL", (user_id,)).rowcount
        u = _conn.execute("UPDATE token_usage SET owner_id = ? WHERE owner_id IS NULL", (user_id,)).rowcount
        legacy = _conn.execute("SELECT data FROM settings WHERE id = 1").fetchone()
        migrated_settings = False
        if legacy:
            has = _conn.execute("SELECT 1 FROM user_settings WHERE user_id = ?", (user_id,)).fetchone()
            if not has:
                _conn.execute(
                    "INSERT OR REPLACE INTO user_settings (user_id, data) VALUES (?, ?)",
                    (user_id, legacy["data"]),
                )
                migrated_settings = True
        _conn.commit()
    return {"tasks": t, "tokenUsage": u, "settings": migrated_settings}


# ---------------- 法规知识库（Improvement.md §4） ----------------
# 个人库 owner_id=用户；公共库 owner_id IS NULL（admin 维护）。
# 检索隔离：用户只能检索 自己的库 + 公共库 的 chunk。

_DOC_META_FIELDS = ("title", "source", "market", "language", "publish_date", "effective_date",
                    "source_url", "status", "error", "chunk_count", "flagged_outdated",
                    "content", "last_indexed_at")


def create_kb(name: str, description: str, scope: str, owner_id: str | None) -> dict:
    now = now_ms()
    kb = {"id": uid("KB"), "owner_id": owner_id, "name": name[:120],
          "description": (description or "")[:500], "scope": scope,
          "created_at": now, "updated_at": now}
    with _lock:
        _conn.execute(
            "INSERT INTO knowledge_bases (id, owner_id, name, description, scope, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (kb["id"], owner_id, kb["name"], kb["description"], scope, now, now),
        )
        _conn.commit()
    return kb


def _kb_from_row(row: Any) -> dict:
    return {"id": row["id"], "ownerId": row["owner_id"], "name": row["name"],
            "description": row["description"], "scope": row["scope"],
            "createdAt": row["created_at"], "updatedAt": row["updated_at"]}


def get_kb(kb_id: str) -> dict | None:
    with _lock:
        row = _conn.execute("SELECT * FROM knowledge_bases WHERE id = ?", (kb_id,)).fetchone()
    return _kb_from_row(row) if row else None


def list_kbs_for_user(user_id: str) -> list[dict]:
    """当前用户可见的知识库：自己的 + 公共库。附文档统计。"""
    with _lock:
        rows = _conn.execute(
            "SELECT * FROM knowledge_bases WHERE owner_id = ? OR owner_id IS NULL ORDER BY created_at ASC",
            (user_id,),
        ).fetchall()
        out = []
        for r in rows:
            kb = _kb_from_row(r)
            stats = _conn.execute(
                "SELECT COUNT(*) AS n, SUM(CASE WHEN status='indexed' THEN 1 ELSE 0 END) AS ok,"
                " SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) AS failed,"
                " SUM(CASE WHEN status='pending' THEN 1 ELSE 0 END) AS pending,"
                " SUM(chunk_count) AS chunks FROM kb_documents WHERE kb_id = ?",
                (kb["id"],),
            ).fetchone()
            kb["docCount"] = int(stats["n"] or 0)
            kb["indexedCount"] = int(stats["ok"] or 0)
            kb["failedCount"] = int(stats["failed"] or 0)
            kb["pendingCount"] = int(stats["pending"] or 0)
            kb["chunkCount"] = int(stats["chunks"] or 0)
            out.append(kb)
    return out


def update_kb(kb_id: str, name: str | None = None, description: str | None = None) -> None:
    sets, vals = [], []
    if name is not None:
        sets.append("name = ?")
        vals.append(name[:120])
    if description is not None:
        sets.append("description = ?")
        vals.append(description[:500])
    if not sets:
        return
    sets.append("updated_at = ?")
    vals.append(now_ms())
    with _lock:
        _conn.execute(f"UPDATE knowledge_bases SET {', '.join(sets)} WHERE id = ?", vals + [kb_id])
        _conn.commit()


def delete_kb(kb_id: str) -> bool:
    """删除知识库并级联清理文档与索引块。"""
    with _lock:
        _conn.execute("DELETE FROM kb_chunks WHERE kb_id = ?", (kb_id,))
        _conn.execute("DELETE FROM kb_documents WHERE kb_id = ?", (kb_id,))
        cur = _conn.execute("DELETE FROM knowledge_bases WHERE id = ?", (kb_id,))
        _conn.commit()
        return cur.rowcount > 0


def kb_visible_to(kb: dict, user_id: str) -> bool:
    return kb.get("ownerId") is None or kb.get("ownerId") == user_id


def kb_manageable_by(kb: dict, user: dict) -> bool:
    """公共库只有 admin 能管；个人库只有属主能管。"""
    if kb.get("ownerId") is None:
        return user.get("role") == "admin"
    return kb.get("ownerId") == user["id"]


def add_kb_document(doc: dict) -> dict:
    now = now_ms()
    doc.setdefault("id", uid("DOC"))
    doc["created_at"], doc["updated_at"] = now, now
    with _lock:
        _conn.execute(
            "INSERT INTO kb_documents (id, kb_id, owner_id, filename, title, source, market, language,"
            " publish_date, effective_date, source_url, status, error, chunk_count, flagged_outdated,"
            " content, created_at, updated_at, last_indexed_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (doc["id"], doc["kb_id"], doc.get("owner_id"), doc["filename"][:200],
             doc.get("title", "")[:200], doc.get("source", "")[:200], doc.get("market", "")[:80],
             doc.get("language", "")[:40], doc.get("publish_date", "")[:20], doc.get("effective_date", "")[:20],
             doc.get("source_url", "")[:500], doc.get("status", "pending"), doc.get("error", "")[:500],
             int(doc.get("chunk_count", 0)), int(doc.get("flagged_outdated", 0)),
             doc.get("content", ""), now, now, doc.get("last_indexed_at")),
        )
        _conn.commit()
    return get_kb_document(doc["id"])


def _doc_from_row(row: Any, with_content: bool = True) -> dict:
    doc = {
        "id": row["id"], "kbId": row["kb_id"], "ownerId": row["owner_id"],
        "filename": row["filename"], "title": row["title"], "source": row["source"],
        "market": row["market"], "language": row["language"],
        "publishDate": row["publish_date"], "effectiveDate": row["effective_date"],
        "sourceUrl": row["source_url"], "status": row["status"], "error": row["error"],
        "chunkCount": row["chunk_count"], "flaggedOutdated": bool(row["flagged_outdated"]),
        "createdAt": row["created_at"], "updatedAt": row["updated_at"],
        "lastIndexedAt": row["last_indexed_at"],
    }
    if with_content:
        doc["content"] = row["content"]
    return doc


def get_kb_document(doc_id: str, with_content: bool = True) -> dict | None:
    with _lock:
        row = _conn.execute("SELECT * FROM kb_documents WHERE id = ?", (doc_id,)).fetchone()
    return _doc_from_row(row, with_content) if row else None


def list_kb_documents(kb_id: str) -> list[dict]:
    with _lock:
        rows = _conn.execute(
            "SELECT * FROM kb_documents WHERE kb_id = ? ORDER BY created_at DESC", (kb_id,)
        ).fetchall()
    return [_doc_from_row(r, with_content=False) for r in rows]


def update_kb_document(doc_id: str, **fields: Any) -> None:
    sets = [(k, v) for k, v in fields.items() if k in _DOC_META_FIELDS]
    if not sets:
        return
    clause = ", ".join(f"{k} = ?" for k, _ in sets)
    vals = []
    for k, v in sets:
        if k == "flagged_outdated":
            v = int(bool(v))
        elif k == "chunk_count":
            v = int(v or 0)
        elif isinstance(v, str):
            v = v[:2000] if k in ("error",) else v
        vals.append(v)
    vals.extend([now_ms(), doc_id])
    with _lock:
        _conn.execute(f"UPDATE kb_documents SET {clause}, updated_at = ? WHERE id = ?", vals)
        _conn.commit()


def delete_kb_document(doc_id: str) -> bool:
    """删除文档并清理其索引块（Improvement.md 4.2）。"""
    with _lock:
        _conn.execute("DELETE FROM kb_chunks WHERE doc_id = ?", (doc_id,))
        cur = _conn.execute("DELETE FROM kb_documents WHERE id = ?", (doc_id,))
        _conn.commit()
        return cur.rowcount > 0


def replace_kb_chunks(doc_id: str, kb_id: str, owner_id: str | None, chunks: list[dict]) -> int:
    """重建文档的索引块（先清后写，重新索引幂等）。"""
    with _lock:
        _conn.execute("DELETE FROM kb_chunks WHERE doc_id = ?", (doc_id,))
        _conn.executemany(
            "INSERT INTO kb_chunks (id, doc_id, kb_id, owner_id, seq, heading, text) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(uid("CHK"), doc_id, kb_id, owner_id, i, (c.get("heading") or "")[:300], c["text"][:2200])
             for i, c in enumerate(chunks)],
        )
        _conn.commit()
    return len(chunks)


def kb_chunks_for_retrieval(owner_id: str | None, kb_ids: list[str] | None = None) -> list[dict]:
    """可检索块：公共库（owner_id IS NULL）+ 当前用户的库；可按 kb_ids 收窄。"""
    sql = ("SELECT c.heading, c.text, c.kb_id, d.title, d.filename, d.flagged_outdated, d.effective_date"
           " FROM kb_chunks c JOIN kb_documents d ON d.id = c.doc_id"
           " WHERE (c.owner_id IS NULL OR c.owner_id = ?)")
    params: list[Any] = [owner_id or ""]
    if kb_ids:
        placeholders = ",".join("?" for _ in kb_ids)
        sql += f" AND c.kb_id IN ({placeholders})"
        params.extend(kb_ids)
    with _lock:
        rows = _conn.execute(sql, params).fetchall()
    return [{
        "heading": r["heading"], "text": r["text"], "kbId": r["kb_id"],
        "source": r["title"] or r["filename"],
        "flaggedOutdated": bool(r["flagged_outdated"]), "effectiveDate": r["effective_date"],
    } for r in rows]


def kb_doc_counts_for_user(user_id: str) -> dict:
    with _lock:
        row = _conn.execute(
            "SELECT COUNT(*) AS n, SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) AS failed"
            " FROM kb_documents WHERE owner_id = ? OR owner_id IS NULL",
            (user_id,),
        ).fetchone()
    return {"total": int(row["n"] or 0), "failed": int(row["failed"] or 0)}


# ---------------- LLM 输入规则（Improvement.md §5） ----------------

_RULE_LIST_FIELDS = ("platforms", "markets", "categories", "languages", "kbIds")


def _rule_from_row(row: Any) -> dict:
    return {
        "id": row["id"], "ownerId": row["owner_id"], "name": row["name"],
        "description": row["description"], "priority": row["priority"],
        "enabled": bool(row["enabled"]),
        "platforms": _load(row["platforms"]), "markets": _load(row["markets"]),
        "categories": _load(row["categories"]), "languages": _load(row["languages"]),
        "kbIds": _load(row["kb_ids"]), "promptHint": row["prompt_hint"],
        "version": row["version"], "createdAt": row["created_at"], "updatedAt": row["updated_at"],
    }


def create_rule(owner_id: str, data: dict) -> dict:
    now = now_ms()
    rule_id = uid("RUL")
    with _lock:
        _conn.execute(
            "INSERT INTO llm_rules (id, owner_id, name, description, priority, enabled, platforms,"
            " markets, categories, languages, kb_ids, prompt_hint, version, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
            (rule_id, owner_id, data["name"][:120], (data.get("description") or "")[:500],
             int(data.get("priority") or 100), int(bool(data.get("enabled", True))),
             _dump(data.get("platforms") or []), _dump(data.get("markets") or []),
             _dump(data.get("categories") or []), _dump(data.get("languages") or []),
             _dump(data.get("kbIds") or []), (data.get("promptHint") or "")[:500], now, now),
        )
        _conn.commit()
    return get_rule(rule_id)


def get_rule(rule_id: str) -> dict | None:
    with _lock:
        row = _conn.execute("SELECT * FROM llm_rules WHERE id = ?", (rule_id,)).fetchone()
    return _rule_from_row(row) if row else None


def list_rules(owner_id: str) -> list[dict]:
    with _lock:
        rows = _conn.execute(
            "SELECT * FROM llm_rules WHERE owner_id = ? ORDER BY priority ASC, created_at ASC", (owner_id,)
        ).fetchall()
    return [_rule_from_row(r) for r in rows]


def list_rules_all() -> list[dict]:
    """全部用户的规则（管理/测试清理用）。"""
    with _lock:
        rows = _conn.execute(
            "SELECT * FROM llm_rules ORDER BY priority ASC, created_at ASC"
        ).fetchall()
    return [_rule_from_row(r) for r in rows]


def update_rule(rule_id: str, data: dict) -> None:
    """更新规则并递增版本号（扫描任务记录的是命中时的版本快照）。"""
    field_map = {"name": "name", "description": "description", "priority": "priority",
                 "enabled": "enabled", "promptHint": "prompt_hint"}
    sets, vals = [], []
    for js_key, col in field_map.items():
        if js_key in data and data[js_key] is not None:
            sets.append(f"{col} = ?")
            v = data[js_key]
            if js_key == "enabled":
                v = int(bool(v))
            elif js_key == "priority":
                v = int(v)
            elif isinstance(v, str):
                v = v[:500] if js_key in ("description", "promptHint") else v[:120]
            vals.append(v)
    for js_key in _RULE_LIST_FIELDS:
        if js_key in data and data[js_key] is not None:
            sets.append(f"{'kb_ids' if js_key == 'kbIds' else js_key} = ?")
            vals.append(_dump([str(x)[:80] for x in (data[js_key] or [])][:20]))
    if not sets:
        return
    sets.append("version = version + 1")
    sets.append("updated_at = ?")
    vals.append(now_ms())
    with _lock:
        _conn.execute(f"UPDATE llm_rules SET {', '.join(sets)} WHERE id = ?", vals + [rule_id])
        _conn.commit()


def delete_rule(rule_id: str) -> bool:
    with _lock:
        cur = _conn.execute("DELETE FROM llm_rules WHERE id = ?", (rule_id,))
        _conn.commit()
        return cur.rowcount > 0
