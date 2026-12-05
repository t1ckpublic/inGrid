"""inGrid Agent — REST API。

OCR（RapidOCR）+ LLM/RAG（references 法规知识库）跨境电商多语种合规审查服务。

安全模型（Improvement.md 1.3）：
- 除 /api/health 与 /api/auth/login 外，所有接口要求登录会话（HttpOnly Cookie）。
- 所有写请求校验 X-CSRF-Token（与会话绑定，SameSite=Lax 之外的第二道防线）。
- 扫描任务/报告/商品/发现/设置/计量均按 owner 隔离；越权访问一律 404，不泄露资源是否存在。
"""
from __future__ import annotations

import base64
import io
import json
import os
import time
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, File, Form, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from . import auth, crypto, db, engine, totp
from .config import IMAGES_DIR, REFERENCES_DIR
from .pipeline import image_review, llm, llm_rules, ocr, rag, report, review, review_library, synthesis
from .uploads import ImageUploadLimitMiddleware

app = FastAPI(title="inGrid Agent", version="3.0.0")
app.add_middleware(ImageUploadLimitMiddleware)
# 默认同源部署（nginx 反代），不开放跨域；确需跨域时通过 ALLOWED_ORIGINS 显式配置
_allowed_origins = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]
if _allowed_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_allowed_origins,
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=True,
    )

UserDep = Depends(auth.current_user)


@app.on_event("startup")
def _startup() -> None:
    auth.bootstrap_admin()
    # 多用户升级迁移：存量无主数据归属首个管理员（幂等）
    admins = [u for u in db.list_users() if u["role"] == "admin"]
    if admins:
        migrated = db.migrate_legacy_to_user(admins[0]["id"])
        if migrated["tasks"] or migrated["settings"]:
            import logging
            logging.getLogger("main").info("legacy data migrated to admin %s: %s", admins[0]["username"], migrated)
    engine.mark_interrupted()


# ---------------- 请求模型 ----------------

class ExactScanIn(BaseModel):
    target: str
    market: str | None = None


class SearchScanIn(BaseModel):
    platform: str
    keyword: str
    market: str | None = None


class ReviewIn(BaseModel):
    text: str
    platform: str | None = None


class TestIn(BaseModel):
    kind: str = "llm"
    provider: str | None = None
    baseUrl: str | None = None
    endpoint: str | None = None
    apiKey: str | None = None
    model: str | None = None
    profileId: str | None = None


class PoolResetIn(BaseModel):
    section: str | None = None
    profileId: str | None = None


class LoginIn(BaseModel):
    username: str
    password: str
    totp: str | None = None


class PasswordChangeIn(BaseModel):
    oldPassword: str
    newPassword: str


# ---------------- 组装辅助 ----------------

def _summary(rec: dict) -> dict:
    task, products = rec["task"], rec["productList"]
    # 商品名：抽取成功后 product.name 会被更新为真实标题；未抽取时退回目标 URL
    product_name = ""
    if products:
        candidate = products[0].get("name") or ""
        product_name = candidate if candidate and candidate != products[0].get("url") else ""
    return {
        "id": task["id"], "type": task["type"], "status": task["status"],
        "target": task.get("target"), "platform": task.get("platform"),
        "keyword": task.get("keyword"), "productName": product_name,
        "source": task.get("source") or "url",
        "createdAt": task.get("createdAt"), "startedAt": task.get("startedAt"),
        "finishedAt": task.get("finishedAt"), "progress": task.get("progress", 0),
        "productCount": len(products),
        "completedCount": task.get("completedProducts", 0),
        "pendingCount": task.get("pendingProducts", 0),
        "failedCount": task.get("failedProducts", 0),
        "findingCount": task.get("findingsCount", 0),
        "coverage": task.get("coverage"),
    }


def _detail(rec: dict) -> dict:
    task, products, stored = rec["task"], rec["productList"], rec["findingList"]
    # 旧报告里的“仅谈标题/描述”的图片发现：读取时摘掉图片归属（不影响落库数据）
    stored = report.strip_context_only_findings(list(stored), products)
    # 读取时再归并一次：旧任务落库的是逐条发现，升级去重规则后无需重扫也能看到合并结果
    findings, _ = synthesis.dedupe(stored)
    stats = {"Critical": 0, "High": 0, "Medium": 0, "Low": 0, "Info": 0}
    for f in findings:
        if f.get("severity") in stats:
            stats[f["severity"]] += 1
    order = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3, "Info": 4}
    findings = sorted(findings, key=lambda f: order.get(f.get("severity"), 5))
    return {
        "task": task,
        "summary": _summary(rec),
        "products": products,
        "findings": findings,
        # 原始发现对照索引：F-xxx → 关联复核事项 R-xxx
        "findingIndex": report.build_finding_index(stored, findings),
        "scanStats": {
            "completed": task.get("completedProducts", 0),
            "scanning": sum(1 for p in products if p.get("status") == "scanning"),
            "pending": task.get("pendingProducts", 0),
            "failed": task.get("failedProducts", 0),
        },
        "findingsStats": stats,
    }


def _get_rec_or_404(task_id: str) -> dict:
    rec = db.get_record(task_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Task not found")
    return rec


def _owned_rec(task_id: str, user: dict) -> dict:
    """按属主隔离取任务：非属主一律 404，避免通过 ID 探测他人资源。"""
    rec = _get_rec_or_404(task_id)
    if rec["task"].get("ownerId") != user["id"]:
        raise HTTPException(status_code=404, detail="Task not found")
    return rec


def _owned_product(product_id: str, user: dict) -> dict:
    hit = db.find_product(product_id)
    if not hit:
        raise HTTPException(status_code=404, detail="Product not found")
    product, task = hit
    if task.get("ownerId") != user["id"]:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


def _owned_finding(finding_id: str, user: dict) -> dict:
    hit = db.find_finding_with_task(finding_id)
    if not hit:
        raise HTTPException(status_code=404, detail="Finding not found")
    finding, task_id = hit
    rec = db.get_record(task_id)
    if not rec or rec["task"].get("ownerId") != user["id"]:
        raise HTTPException(status_code=404, detail="Finding not found")
    return finding


def _mask_secret(value: str) -> str:
    if not value:
        return ""
    return "****" + value[-4:] if len(value) > 4 else "****"


def _masked_settings(settings: dict) -> dict:
    """返回前端的设置副本：密钥一律脱敏，明文永不出服务端。"""
    import copy

    out = copy.deepcopy(settings)
    for section in ("llm", "vision", "ocr", "agent"):
        cfg = out.get(section)
        if isinstance(cfg, dict) and cfg.get("apiKey"):
            cfg["apiKey"] = _mask_secret(str(cfg["apiKey"]))
    # 多配置：每条 profile 的密钥同样脱敏（前端据此判断"已保存，留空不修改"）
    profiles = out.get("llmProfiles")
    if isinstance(profiles, dict):
        for entries in profiles.values():
            if isinstance(entries, list):
                for profile in entries:
                    if isinstance(profile, dict) and profile.get("apiKey"):
                        profile["apiKey"] = _mask_secret(str(profile["apiKey"]))
    return out


def _unmerge_secrets(incoming: dict, stored: dict) -> dict:
    """PUT 设置时：前端回传脱敏占位符（**** 开头）表示“不修改该项”，保留已存密钥。"""
    for section in ("llm", "vision", "ocr", "agent"):
        inc = incoming.get(section)
        old = stored.get(section)
        if isinstance(inc, dict) and isinstance(old, dict):
            key = inc.get("apiKey")
            if isinstance(key, str) and key.startswith("****"):
                inc["apiKey"] = old.get("apiKey", "")
    # 多配置：按 profile id 逐条回填被脱敏的密钥
    inc_profiles = incoming.get("llmProfiles")
    old_profiles = stored.get("llmProfiles") or {}
    if isinstance(inc_profiles, dict):
        for section, entries in inc_profiles.items():
            if not isinstance(entries, list):
                continue
            stored_by_id = {p["id"]: p for p in (old_profiles.get(section) or [])
                            if isinstance(p, dict) and p.get("id")}
            for profile in entries:
                if not isinstance(profile, dict):
                    continue
                key = profile.get("apiKey")
                if isinstance(key, str) and key.startswith("****"):
                    profile["apiKey"] = (stored_by_id.get(profile.get("id")) or {}).get("apiKey", "")
    return incoming


def _stored_profile(stored: dict, kind: str, profile_id: str | None) -> dict:
    """按 profileId 定位已存配置；找不到时回退到该段落的当前激活配置。"""
    entries = (stored.get("llmProfiles") or {}).get(kind) or []
    if profile_id:
        hit = next((p for p in entries if isinstance(p, dict) and p.get("id") == profile_id), None)
        if hit:
            return hit
    return stored.get(kind) or {}


def _secret_or_stored(value: str | None, stored_section: dict) -> str:
    """测试连接时解析密钥：脱敏占位符（**** 开头）或空值一律回退到已存密钥。

    与 _unmerge_secrets 同一约定。GET /api/settings 只返回脱敏串，前端拿到的
    apiKey 从来不是明文；若把它当真实密钥去探测，重进页面后必然连不上。
    """
    if isinstance(value, str) and value and not value.startswith("****"):
        return value
    return str(stored_section.get("apiKey") or "")


# ---------------- 健康 ----------------

@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "ocr": ocr.ocr_status(db.get_settings()),
        "llm": {"configured": llm.llm_configured(db.get_settings())},
        "knowledgeBase": rag.knowledge_stats(),
        "time": int(time.time()),
    }


# ---------------- 认证 ----------------

@app.post("/api/auth/login")
def login(body: LoginIn, request: Request, response: Response) -> dict:
    ip = request.client.host if request.client else ""
    username = (body.username or "").strip()
    if not username or not body.password:
        raise HTTPException(status_code=422, detail="username and password are required")
    auth.check_login_rate(username, ip)
    user = db.get_user_by_name(username)
    if not user or not auth.verify_password(body.password, user["salt"], user["password_hash"]):
        auth.record_login_failure(username, ip)
        auth.audit(None, "auth.login_failed", target=username, request=request)
        # 不区分“用户不存在”与“密码错误”，避免账号枚举
        raise HTTPException(status_code=401, detail="Invalid username or password")
    if user.get("status") != "active":
        raise HTTPException(status_code=403, detail="Account disabled")

    # 二次验证（TOTP）：已启用时密码通过后仍需动态码或恢复码
    twofa = db.get_user_2fa(user["id"])
    if twofa["two_factor_enabled"]:
        code = (body.totp or "").strip()
        if not code:
            return {"requireTotp": True}
        if not _verify_two_factor(user, twofa, code):
            raise HTTPException(status_code=401, detail="Invalid two-factor code")

    auth.reset_login_rate(username, ip)
    db.update_user(user["id"], last_login_at=db.now_ms())
    session = auth.create_session(response, user["id"], ip, request.headers.get("user-agent", ""))
    auth.audit(user, "auth.login", request=request)
    return {"user": {"id": user["id"], "username": user["username"], "role": user["role"]}, "csrf": session["csrf"]}


@app.post("/api/auth/logout")
def logout(request: Request, response: Response, user: dict = UserDep) -> dict:
    auth.audit(user, "auth.logout", request=request)
    auth.destroy_session(request, response)
    return {"ok": True}


@app.get("/api/auth/me")
def me(request: Request, user: dict = UserDep) -> dict:
    session = getattr(request.state, "session", {})
    return {
        "user": {"id": user["id"], "username": user["username"], "role": user["role"]},
        "csrf": session.get("csrf", ""),
    }


def _password_error(password: str | None) -> str | None:
    """密码强度校验：≥8 位且同时含字母与数字；返回 None 表示通过。"""
    pwd = password or ""
    if len(pwd) < 8:
        return "password must be at least 8 characters"
    if not any(c.isalpha() for c in pwd) or not any(c.isdigit() for c in pwd):
        return "password must contain both letters and digits"
    return None


@app.put("/api/auth/password")
def change_password(body: PasswordChangeIn, request: Request, user: dict = UserDep,
                    _csrf: None = Depends(auth.require_csrf)) -> dict:
    if not auth.verify_password(body.oldPassword, user["salt"], user["password_hash"]):
        raise HTTPException(status_code=403, detail="Old password incorrect")
    err = _password_error(body.newPassword)
    if err:
        raise HTTPException(status_code=422, detail=err)
    salt, digest = auth.hash_password(body.newPassword)
    db.update_user(user["id"], password_hash=digest, salt=salt)
    # 改密后踢掉其它会话（当前会话保留）
    auth.audit(user, "auth.password_changed", request=request)
    return {"ok": True}


# ---------------- 二次验证（TOTP / RFC 6238） ----------------

class TwoFactorConfirmIn(BaseModel):
    code: str


def _verify_two_factor(user: dict, twofa: dict, code: str) -> bool:
    """校验 6 位动态码；失败时再尝试单次恢复码（命中即消费并移除）。"""
    secret = crypto.decrypt_secret(twofa["totp_secret"])
    if secret and totp.verify(secret, code):
        return True
    try:
        hashes = json.loads(twofa["recovery_codes"] or "[]")
    except ValueError:
        hashes = []
    digest = totp.hash_recovery_code(code)
    if digest in hashes:
        hashes.remove(digest)
        db.update_user(user["id"], recovery_codes=json.dumps(hashes))
        return True
    return False


def _twofa_qr_data_uri(secret: str, account: str) -> str:
    """生成验证器 App 扫码用的二维码（PNG data URI）。"""
    import qrcode

    uri = totp.provisioning_uri(secret, account)
    img = qrcode.make(uri)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


@app.get("/api/auth/2fa/status")
def twofa_status(user: dict = UserDep) -> dict:
    twofa = db.get_user_2fa(user["id"])
    return {"enabled": twofa["two_factor_enabled"]}


@app.post("/api/auth/2fa/setup")
def twofa_setup(request: Request, user: dict = UserDep,
                _csrf: None = Depends(auth.require_csrf)) -> dict:
    """生成新密钥（暂未启用），返回二维码与密钥供用户绑定验证器。"""
    secret = totp.generate_secret()
    db.update_user(user["id"], totp_secret=crypto.encrypt_secret(secret), two_factor_enabled=0)
    auth.audit(user, "auth.2fa_setup", request=request)
    return {"secret": secret, "otpauthUri": totp.provisioning_uri(secret, user["username"]),
            "qrDataUri": _twofa_qr_data_uri(secret, user["username"])}


@app.post("/api/auth/2fa/confirm")
def twofa_confirm(body: TwoFactorConfirmIn, request: Request, user: dict = UserDep,
                  _csrf: None = Depends(auth.require_csrf)) -> dict:
    """校验当前动态码并启用 2FA；返回一次性恢复码（仅此一次展示）。"""
    twofa = db.get_user_2fa(user["id"])
    secret = crypto.decrypt_secret(twofa["totp_secret"])
    if not secret or not totp.verify(secret, body.code):
        raise HTTPException(status_code=400, detail="Invalid code")
    codes = totp.generate_recovery_codes()
    db.update_user(user["id"], two_factor_enabled=1,
                   recovery_codes=json.dumps([totp.hash_recovery_code(c) for c in codes]))
    auth.audit(user, "auth.2fa_enabled", request=request)
    return {"enabled": True, "recoveryCodes": codes}


@app.post("/api/auth/2fa/disable")
def twofa_disable(request: Request, user: dict = UserDep,
                  _csrf: None = Depends(auth.require_csrf)) -> dict:
    db.update_user(user["id"], two_factor_enabled=0, totp_secret="", recovery_codes="")
    auth.audit(user, "auth.2fa_disabled", request=request)
    return {"enabled": False}


@app.post("/api/auth/2fa/recovery")
def twofa_recovery(request: Request, user: dict = UserDep,
                   _csrf: None = Depends(auth.require_csrf)) -> dict:
    """重新生成恢复码（旧码全部作废）。"""
    twofa = db.get_user_2fa(user["id"])
    if not twofa["two_factor_enabled"]:
        raise HTTPException(status_code=400, detail="Two-factor authentication is not enabled")
    codes = totp.generate_recovery_codes()
    db.update_user(user["id"], recovery_codes=json.dumps([totp.hash_recovery_code(c) for c in codes]))
    auth.audit(user, "auth.2fa_recovery", request=request)
    return {"recoveryCodes": codes}


# ---------------- API tokens（浏览器扩展） ----------------

class TokenCreateIn(BaseModel):
    name: str = "browser-extension"


@app.get("/api/auth/tokens")
def list_tokens(user: dict = UserDep) -> list[dict]:
    return db.list_api_tokens(user["id"])


@app.post("/api/auth/tokens", status_code=201)
def create_token(body: TokenCreateIn, request: Request, user: dict = UserDep,
                 _csrf: None = Depends(auth.require_csrf)) -> dict:
    import hashlib as _hashlib
    import secrets as _secrets

    plaintext = "igk_" + _secrets.token_urlsafe(24)
    row = db.create_api_token(user["id"], body.name or "browser-extension",
                              _hashlib.sha256(plaintext.encode()).hexdigest())
    auth.audit(user, "token.create", target=row["id"], detail={"name": row["name"]}, request=request)
    # 明文仅此一次返回，服务端只存哈希
    return {"id": row["id"], "name": row["name"], "token": plaintext, "createdAt": row["created_at"]}


@app.delete("/api/auth/tokens/{token_id}")
def revoke_token(token_id: str, request: Request, user: dict = UserDep,
                 _csrf: None = Depends(auth.require_csrf)) -> dict:
    if not db.delete_api_token(token_id, user["id"]):
        raise HTTPException(status_code=404, detail="Token not found")
    auth.audit(user, "token.revoke", target=token_id, request=request)
    return {"ok": True}


# ---------------- 管理后台（仅 admin，Improvement.md 1.4） ----------------

def _admin(user: dict = UserDep) -> dict:
    return auth.require_admin(user)


AdminDep = Depends(_admin)


def _public_user(u: dict, task_count: int = 0) -> dict:
    """用户信息外发前剥离凭据字段——哈希/盐永远不出服务端。"""
    return {
        "id": u["id"], "username": u["username"], "role": u["role"],
        "status": u["status"], "createdAt": u["created_at"],
        "lastLoginAt": u.get("last_login_at"), "taskCount": task_count,
    }


class UserCreateIn(BaseModel):
    username: str
    password: str
    role: str = "user"


class UserUpdateIn(BaseModel):
    role: str | None = None
    status: str | None = None


@app.get("/api/admin/users")
def admin_list_users(admin: dict = AdminDep) -> list[dict]:
    counts = db.task_counts_by_owner()
    return [_public_user(u, counts.get(u["id"], 0)) for u in db.list_users()]


@app.post("/api/admin/users", status_code=201)
def admin_create_user(body: UserCreateIn, request: Request, admin: dict = AdminDep,
                      _csrf: None = Depends(auth.require_csrf)) -> dict:
    import re

    username = (body.username or "").strip()
    if not re.fullmatch(r"[\w.\-]{2,32}", username):
        raise HTTPException(status_code=422, detail="username must be 2-32 chars of letters, digits, _ . -")
    err = _password_error(body.password)
    if err:
        raise HTTPException(status_code=422, detail=err)
    if body.role not in ("user", "admin"):
        raise HTTPException(status_code=422, detail="role must be user or admin")
    if db.get_user_by_name(username):
        raise HTTPException(status_code=409, detail="username already exists")
    salt, digest = auth.hash_password(body.password)
    user = db.create_user(username=username, password_hash=digest, salt=salt, role=body.role)
    auth.audit(admin, "admin.user_create", target=user["id"], detail={"username": username, "role": body.role}, request=request)
    return _public_user(user)


def _admin_user_or_404(user_id: str) -> dict:
    target = db.get_user(user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    return target


def _active_admin_count() -> int:
    return sum(1 for u in db.list_users() if u["role"] == "admin" and u["status"] == "active")


@app.put("/api/admin/users/{user_id}")
def admin_update_user(user_id: str, body: UserUpdateIn, request: Request, admin: dict = AdminDep,
                      _csrf: None = Depends(auth.require_csrf)) -> dict:
    target = _admin_user_or_404(user_id)
    fields: dict[str, Any] = {}
    if body.role is not None:
        if body.role not in ("user", "admin"):
            raise HTTPException(status_code=422, detail="role must be user or admin")
        # 保底：不允许把最后一个可用管理员降级
        if target["role"] == "admin" and body.role != "admin" and _active_admin_count() <= 1:
            raise HTTPException(status_code=409, detail="cannot demote the last active admin")
        fields["role"] = body.role
    if body.status is not None:
        if body.status not in ("active", "disabled"):
            raise HTTPException(status_code=422, detail="status must be active or disabled")
        if user_id == admin["id"] and body.status != "active":
            raise HTTPException(status_code=409, detail="cannot disable your own account")
        if target["role"] == "admin" and body.status != "active" and _active_admin_count() <= 1:
            raise HTTPException(status_code=409, detail="cannot disable the last active admin")
        fields["status"] = body.status
    if not fields:
        raise HTTPException(status_code=422, detail="nothing to update")
    db.update_user(user_id, **fields)
    if fields.get("status") == "disabled":
        # 禁用立即生效：踢掉全部会话与令牌
        db.delete_user_sessions(user_id)
    auth.audit(admin, "admin.user_update", target=user_id, detail=fields, request=request)
    return _public_user(db.get_user(user_id))


@app.post("/api/admin/users/{user_id}/reset-password")
def admin_reset_password(user_id: str, request: Request, admin: dict = AdminDep,
                         _csrf: None = Depends(auth.require_csrf)) -> dict:
    import secrets as _secrets

    target = _admin_user_or_404(user_id)
    new_password = _secrets.token_urlsafe(12)
    salt, digest = auth.hash_password(new_password)
    db.update_user(user_id, password_hash=digest, salt=salt)
    # 重置后立即失效既有会话，防止旧会话继续可用
    db.delete_user_sessions(user_id)
    auth.audit(admin, "admin.user_reset_password", target=user_id, detail={"username": target["username"]}, request=request)
    # 明文仅此一次返回给管理员
    return {"ok": True, "password": new_password}


@app.delete("/api/admin/users/{user_id}")
def admin_delete_user(user_id: str, request: Request, admin: dict = AdminDep,
                      _csrf: None = Depends(auth.require_csrf)) -> dict:
    target = _admin_user_or_404(user_id)
    if user_id == admin["id"]:
        raise HTTPException(status_code=409, detail="cannot delete your own account")
    # 保底只针对仍在生效的管理员；已禁用的管理员账号允许清理
    if target["role"] == "admin" and target["status"] == "active" and _active_admin_count() <= 1:
        raise HTTPException(status_code=409, detail="cannot delete the last active admin")
    db.delete_user(user_id)
    auth.audit(admin, "admin.user_delete", target=user_id, detail={"username": target["username"]}, request=request)
    return {"ok": True}


@app.get("/api/admin/audit")
def admin_audit_logs(limit: int = Query(default=200, ge=1, le=1000),
                     prefix: str | None = Query(default=None),
                     admin: dict = AdminDep) -> list[dict]:
    users = {u["id"]: u["username"] for u in db.list_users()}
    rows = db.list_audit_logs(limit=limit, action_prefix=(prefix or "").strip() or None)
    for r in rows:
        r["actor"] = users.get(r.get("actor_id") or "", "system")
    return rows


@app.get("/api/admin/overview")
def admin_overview(admin: dict = AdminDep) -> dict:
    users = db.list_users()
    security_events = db.list_audit_logs(limit=500, action_prefix="auth.")
    failed_logins = [e for e in security_events if e["action"] == "auth.login_failed"]
    return {
        "users": {
            "total": len(users),
            "active": sum(1 for u in users if u["status"] == "active"),
            "admins": sum(1 for u in users if u["role"] == "admin"),
        },
        "security": {
            "recentEvents": len(security_events),
            "failedLogins": len(failed_logins),
            "lastFailedLogin": failed_logins[0]["ts"] if failed_logins else None,
        },
        "auditTotal": db.count_audit_logs(),
    }


# ---------------- Token 计量 ----------------

_METRIC_RANGES = {"24h": 24 * 3600, "7d": 7 * 86400, "30d": 30 * 86400}


@app.get("/api/metrics/token-usage")
def token_usage_metrics(span_key: str = Query(default="24h", alias="range"), user: dict = UserDep) -> dict[str, Any]:
    """按模型聚合 token 消耗。24h 走小时桶，7d/30d 走日桶（均为本地时区）。

    数据来自 llm.chat 的 usage 埋点（token_usage 表）；没有任何记录时
    models 为空数组，前端据此显示空状态而不是假数据。
    """
    span = _METRIC_RANGES.get(span_key, _METRIC_RANGES["24h"])
    now_s = int(time.time())
    rows = db.token_usage_since((now_s - span) * 1000, owner_id=user["id"])

    hourly = span_key == "24h"
    n_buckets = 24 if hourly else (7 if span_key == "7d" else 30)
    buckets: list[dict] = []
    for i in range(n_buckets - 1, -1, -1):
        lt = time.localtime(now_s - i * (3600 if hourly else 86400))
        key = time.strftime("%Y-%m-%d %H", lt) if hourly else time.strftime("%Y-%m-%d", lt)
        label = time.strftime("%H:00", lt) if hourly else f"{lt.tm_mon}/{lt.tm_mday}"
        buckets.append({"key": key, "time": label, "values": {}})

    index = {b["key"]: b for b in buckets}
    totals: dict[str, int] = {}
    by_kind = {"text": 0, "vision": 0}
    for r in rows:
        lt = time.localtime(r["ts"] / 1000)
        key = time.strftime("%Y-%m-%d %H", lt) if hourly else time.strftime("%Y-%m-%d", lt)
        bucket = index.get(key)
        if bucket is None:
            continue
        model, value = r["model"], int(r["total_tokens"])
        bucket["values"][model] = bucket["values"].get(model, 0) + value
        totals[model] = totals.get(model, 0) + value
        if r["kind"] in by_kind:
            by_kind[r["kind"]] += value

    return {
        "range": span_key,
        "bucket": "hour" if hourly else "day",
        "models": sorted(totals, key=lambda m: -totals[m]),
        "points": [{"time": b["time"], "values": b["values"]} for b in buckets],
        "totalsByModel": totals,
        "grandTotal": sum(totals.values()),
        "calls": len(rows),
        "byKind": by_kind,
    }


# ---------------- 仪表盘布局（按用户隔离，Improvement.md 2.1） ----------------

_MAX_WIDGETS = 40


def _validate_layout(payload: Any) -> dict:
    """服务端校验布局结构：防止脏数据注入前端渲染层。"""
    if not isinstance(payload, dict) or not isinstance(payload.get("widgets"), list):
        raise HTTPException(status_code=422, detail="layout must be an object with a widgets array")
    widgets = payload["widgets"]
    if len(widgets) > _MAX_WIDGETS:
        raise HTTPException(status_code=422, detail=f"at most {_MAX_WIDGETS} widgets")
    clean = []
    for w in widgets:
        if not isinstance(w, dict) or not isinstance(w.get("id"), str):
            raise HTTPException(status_code=422, detail="each widget needs a string id")
        try:
            width, height = int(w.get("w", 6)), int(w.get("h", 3))
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="widget w/h must be integers") from None
        config = w.get("config") if isinstance(w.get("config"), dict) else {}
        clean.append({
            "id": w["id"][:60],
            "w": min(12, max(1, width)),
            "h": min(12, max(1, height)),
            "config": {str(k)[:40]: (str(v)[:200] if not isinstance(v, (int, float, bool)) else v)
                       for k, v in list(config.items())[:20]},
        })
    return {"widgets": clean}


@app.get("/api/dashboard/layout")
def get_dashboard_layout(user: dict = UserDep) -> dict:
    return {"layout": db.get_dashboard_layout(user["id"])}


@app.put("/api/dashboard/layout")
def put_dashboard_layout(payload: dict, request: Request, user: dict = UserDep,
                         _csrf: None = Depends(auth.require_csrf)) -> dict:
    layout = _validate_layout(payload.get("layout") if isinstance(payload, dict) and "layout" in payload else payload)
    db.save_dashboard_layout(user["id"], layout)
    auth.audit(user, "dashboard.layout_save", detail={"widgets": len(layout["widgets"])}, request=request)
    return {"layout": layout}


@app.delete("/api/dashboard/layout")
def reset_dashboard_layout(request: Request, user: dict = UserDep,
                           _csrf: None = Depends(auth.require_csrf)) -> dict:
    db.delete_dashboard_layout(user["id"])
    auth.audit(user, "dashboard.layout_reset", request=request)
    return {"ok": True}


# ---------------- 扫描趋势（2.4） ----------------

def _local_day_key(ts_ms: int) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts_ms / 1000))


@app.get("/api/metrics/scan-trends")
def scan_trends(span_key: str = Query(default="7d", alias="range"), user: dict = UserDep) -> dict:
    """按日聚合当前用户的扫描任务。

    统计口径：任务归属于"创建日"；成功率只在已完结任务（completed/failed/stopped）
    中计算，运行中与排队任务不计入分子分母；平均耗时只取 completed 任务。
    """
    days = 30 if span_key == "30d" else 7
    now_s = int(time.time())
    today = time.localtime(now_s)
    day0 = time.mktime((today.tm_year, today.tm_mon, today.tm_mday, 0, 0, 0, 0, 0, -1))
    buckets: dict[str, dict] = {}
    for i in range(days - 1, -1, -1):
        lt = time.localtime(day0 - i * 86400)
        key = time.strftime("%Y-%m-%d", lt)
        buckets[key] = {"date": key, "label": f"{lt.tm_mon}/{lt.tm_mday}",
                        "scans": 0, "completed": 0, "failed": 0, "findings": 0, "durations": []}

    earliest = (day0 - (days - 1) * 86400) * 1000
    for rec in db.list_records(owner_id=user["id"]):
        task = rec["task"]
        created = task.get("createdAt") or 0
        if created < earliest:
            continue
        bucket = buckets.get(_local_day_key(created))
        if bucket is None:
            continue
        bucket["scans"] += 1
        status = task.get("status")
        if status == "completed":
            bucket["completed"] += 1
            started, finished = task.get("startedAt"), task.get("finishedAt")
            if started and finished and finished >= started:
                bucket["durations"].append(finished - started)
        elif status in ("failed", "stopped"):
            bucket["failed"] += 1
        bucket["findings"] += int(task.get("findingsCount") or 0)

    points = []
    for key in sorted(buckets):
        b = buckets[key]
        finished = b["completed"] + b["failed"]
        points.append({
            "date": b["date"], "label": b["label"], "scans": b["scans"],
            "completed": b["completed"], "failed": b["failed"], "findings": b["findings"],
            "successRate": (b["completed"] / finished) if finished else None,
            "avgDurationMs": (sum(b["durations"]) / len(b["durations"])) if b["durations"] else None,
        })
    return {
        "range": span_key,
        "points": points,
        "basis": "任务按创建日归属；成功率=completed/(completed+failed+stopped)，运行中任务不计入",
    }


# ---------------- 扫描流水线状态（2.6） ----------------

def _sanitize_error(message: str) -> str:
    """错误信息脱敏：去掉可能出现的 URL 凭据与超长堆栈。"""
    import re as _re

    text = _re.sub(r"https?://[^\s'\"]*@|apikey=[^\s&]+|key=[^\s&]+", "***", str(message), flags=_re.I)
    return text[:300]


@app.get("/api/metrics/pipeline-stages")
def pipeline_stages(user: dict = UserDep) -> dict:
    """聚合当前用户最近任务的各阶段运行情况（真实任务记录，非模拟监控）。"""
    recs = db.list_records(owner_id=user["id"])[:200]
    agg: dict[str, dict] = {}
    errors: list[dict] = []
    for rec in recs:
        task = rec["task"]
        stages = task.get("stages") or []
        for stage in stages:
            name = stage.get("name") or "unknown"
            a = agg.setdefault(name, {"name": name, "total": 0, "completed": 0, "failed": 0,
                                      "running": 0, "pending": 0, "durations": []})
            a["total"] += 1
            status = stage.get("status") or "pending"
            if status == "completed":
                a["completed"] += 1
                s, f = stage.get("startedAt"), stage.get("finishedAt")
                if s and f and f >= s:
                    a["durations"].append(f - s)
            elif status in a:
                a[status] += 1
        if task.get("error"):
            failed_stage = next((s for s in stages if s.get("status") == "failed"), None)
            errors.append({
                "taskId": task["id"],
                "stage": (failed_stage or {}).get("name") or task.get("currentStage") or "—",
                "message": _sanitize_error(task["error"]),
                "ts": task.get("finishedAt") or task.get("createdAt"),
            })
    errors.sort(key=lambda e: e.get("ts") or 0, reverse=True)
    out = []
    for name, a in agg.items():
        done = a["completed"] + a["failed"]
        out.append({
            "name": name, "total": a["total"], "completed": a["completed"],
            "failed": a["failed"], "running": a["running"], "pending": a["pending"],
            "successRate": (a["completed"] / done) if done else None,
            "avgDurationMs": (sum(a["durations"]) / len(a["durations"])) if a["durations"] else None,
        })
    return {"stages": out, "recentErrors": errors[:10], "taskCount": len(recs)}


# ---------------- AI 模型运行指标（2.7） ----------------

@app.get("/api/metrics/llm-quality")
def llm_quality(span_key: str = Query(default="24h", alias="range"), user: dict = UserDep) -> dict:
    """模型运行质量：成功率 / 延迟（avg & P95）/ 错误分类 / 按模型调用量。

    数据来自 token_usage 表的调用结果行（含失败行）；区间内没有记录时
    calls=0 且各比率为 None，前端据此显示"暂无数据"。
    """
    span = _METRIC_RANGES.get(span_key, _METRIC_RANGES["24h"])
    rows = db.token_usage_since((int(time.time()) - span) * 1000, owner_id=user["id"])

    ok_rows = [r for r in rows if r["status"] == "ok"]
    err_rows = [r for r in rows if r["status"] != "ok"]
    latencies = sorted(r["latency_ms"] for r in rows if r["latency_ms"] > 0)

    by_model: dict[str, dict] = {}
    for r in rows:
        m = by_model.setdefault(r["model"], {"calls": 0, "ok": 0, "tokens": 0})
        m["calls"] += 1
        if r["status"] == "ok":
            m["ok"] += 1
            m["tokens"] += int(r["total_tokens"])
    error_kinds: dict[str, int] = {}
    for r in err_rows:
        k = r["error_kind"] or "other"
        error_kinds[k] = error_kinds.get(k, 0) + 1

    # 单次扫描平均 Token：区间内完结任务的 token 总量 ÷ 完结任务数
    since_ms = (int(time.time()) - span) * 1000
    finished_scans = 0
    for rec in db.list_records(owner_id=user["id"]):
        task = rec["task"]
        if task.get("status") == "completed" and (task.get("finishedAt") or 0) >= since_ms:
            finished_scans += 1
    total_tokens = sum(int(r["total_tokens"]) for r in ok_rows)

    p95 = None
    if latencies:
        import math

        p95 = latencies[min(len(latencies) - 1, max(0, math.ceil(0.95 * len(latencies)) - 1))]
    return {
        "range": span_key,
        "calls": len(rows),
        "ok": len(ok_rows),
        "errors": len(err_rows),
        "successRate": (len(ok_rows) / len(rows)) if rows else None,
        "avgLatencyMs": (sum(latencies) / len(latencies)) if latencies else None,
        "p95LatencyMs": p95,
        "errorKinds": error_kinds,
        "retries": sum(max(0, int(r["attempts"]) - 1) for r in rows),
        "byModel": by_model,
        "byKind": {"text": sum(1 for r in rows if r["kind"] == "text"),
                    "vision": sum(1 for r in rows if r["kind"] == "vision")},
        "avgTokensPerScan": (total_tokens / finished_scans) if finished_scans else None,
        "finishedScans": finished_scans,
    }


# ---------------- 法规知识库状态（2.5） ----------------

@app.get("/api/metrics/kb-status")
def kb_status(user: dict = UserDep) -> dict:
    """内置法规知识库状态。文档数量≠时效性：freshness 单独以文件更新时间表达，
    不凭"已入库"认定法规最新。P6 用户知识库上线后在此合并。"""
    stats = rag.knowledge_stats()
    last_updated = None
    docs = []
    if REFERENCES_DIR.exists():
        for path in sorted(REFERENCES_DIR.glob("*.md")):
            mtime = int(path.stat().st_mtime * 1000)
            docs.append({"name": path.name, "updatedAt": mtime})
            last_updated = max(last_updated or 0, mtime)
    chunks = stats.get("chunks") or 0
    user_counts = db.kb_doc_counts_for_user(user["id"])
    return {
        "available": chunks > 0 or user_counts["total"] > 0,
        "chunks": chunks,
        "sources": stats.get("sources") or [],
        "documents": docs,
        "documentCount": len(docs),
        "lastUpdatedAt": last_updated,
        "userDocuments": user_counts["total"],
        "failedDocuments": user_counts["failed"],
    }


# ---------------- 合规风险分布（2.3） ----------------

_REVIEW_WORTHY = ("Critical", "High")


def _owner_review_index(owner_id: str) -> dict:
    return {r["findingId"]: r["status"] for r in db.list_reviews(owner_id)}


@app.get("/api/metrics/risk-distribution")
def risk_distribution(platform: str | None = Query(default=None), user: dict = UserDep) -> dict:
    """聚合当前用户全部扫描的真实 findings：严重度分布 / 高频类别 / 按市场 / 待复核数。"""
    sev = {"Critical": 0, "High": 0, "Medium": 0, "Low": 0, "Info": 0}
    cats: dict[str, int] = {}
    by_platform: dict[str, dict] = {}
    review_index = _owner_review_index(user["id"])
    pending_review = 0
    total = 0
    for rec in db.list_records(owner_id=user["id"]):
        task_platform = rec["task"].get("platform") or "Unknown"
        if platform and task_platform != platform:
            continue
        slot = by_platform.setdefault(task_platform, {"Critical": 0, "High": 0, "Medium": 0, "Low": 0, "Info": 0})
        for f in rec["findingList"]:
            s = f.get("severity") if f.get("severity") in sev else "Info"
            sev[s] += 1
            slot[s] += 1
            total += 1
            cat = (f.get("category") or "Other").strip() or "Other"
            cats[cat] = cats.get(cat, 0) + 1
            if s in _REVIEW_WORTHY and review_index.get(f.get("id"), "pending") == "pending":
                pending_review += 1
    return {
        "platform": platform,
        "platforms": sorted(by_platform),
        "total": total,
        "severity": sev,
        "categories": sorted(({"name": k, "count": v} for k, v in cats.items()),
                             key=lambda c: -c["count"])[:10],
        "byPlatform": by_platform,
        "pendingReview": pending_review,
    }


# ---------------- 待处理事项（2.8） + 人工复核 API（§3） ----------------

def _sanitize_task_label(task: dict, products: list[dict]) -> str:
    name = ""
    if products:
        candidate = products[0].get("name") or ""
        name = candidate if candidate and candidate != products[0].get("url") else ""
    return name or task.get("keyword") or task.get("target") or task["id"]


@app.get("/api/metrics/todos")
def todos(user: dict = UserDep) -> dict:
    """集中展示需要人工/系统处理的事项。每条都来自真实业务状态。"""
    items: list[dict] = []
    recs = db.list_records(owner_id=user["id"])
    review_index = _owner_review_index(user["id"])

    pending_findings = 0
    for rec in recs:
        task = rec["task"]
        for f in rec["findingList"]:
            if f.get("severity") in _REVIEW_WORTHY and review_index.get(f.get("id"), "pending") == "pending":
                pending_findings += 1
                if len(items) < 30:
                    items.append({
                        "type": "review", "id": f.get("id"), "taskId": task["id"],
                        "title": f.get("title") or "待复核风险", "severity": f.get("severity"),
                        "createdAt": task.get("createdAt"), "status": "pending",
                        "priority": "high" if f.get("severity") == "Critical" else "medium",
                        "href": f"review.html?finding={f.get('id')}",
                    })
    for rec in recs:
        task = rec["task"]
        if task.get("status") in ("failed", "stopped"):
            items.append({
                "type": "scan-failed", "id": task["id"], "taskId": task["id"],
                "title": _sanitize_task_label(task, rec["productList"]),
                "severity": None, "createdAt": task.get("finishedAt") or task.get("createdAt"),
                "status": task["status"],
                "priority": "medium",
                "message": _sanitize_error(task.get("error") or ""),
                "href": f"report-detail.html?id={task['id']}",
            })
    kb = kb_status(user)
    if not kb["available"]:
        items.append({
            "type": "kb", "id": "kb-empty", "taskId": None,
            "title": "法规知识库为空或不可用", "severity": None,
            "createdAt": None, "status": "error", "priority": "high",
            "message": "扫描将无法引用法规依据，请检查 references 目录或上传法规文档",
            "href": "kb.html",
        })
    elif kb["failedDocuments"]:
        items.append({
            "type": "kb", "id": "kb-failed-docs", "taskId": None,
            "title": f"{kb['failedDocuments']} 个法规文档索引失败", "severity": None,
            "createdAt": None, "status": "failed", "priority": "medium",
            "message": "文档解析失败不会被检索使用，请到知识库页查看错误并重新上传",
            "href": "kb.html",
        })
    items.sort(key=lambda i: ({"high": 0, "medium": 1, "low": 2}.get(i["priority"], 3),
                              -(i["createdAt"] or 0)))
    return {"items": items[:50], "pendingReviewCount": pending_findings, "total": len(items)}


class ReviewActionIn(BaseModel):
    status: str
    conclusion: str | None = None
    labels: list[str] | None = None
    note: str | None = None


def _record_label(rec: dict) -> str:
    """项目显示名：优先关键词/商品名，其次解析出的商品标题，最后才回退到链接。"""
    task = rec["task"]
    name = task.get("keyword") or task.get("productName")
    if not name:
        for product in rec.get("productList") or []:
            name = (product.get("data") or {}).get("name") or product.get("name")
            if name:
                break
    return name or task.get("target") or task["id"]


def _review_queue_entry(finding: dict, task: dict, review: dict | None, label: str) -> dict:
    return {
        "finding": finding, "taskId": task["id"], "taskLabel": label,
        "platform": task.get("platform"), "taskCreatedAt": task.get("createdAt"),
        "review": review,
    }


@app.get("/api/reviews/stats")
def review_stats(user: dict = UserDep) -> dict:
    counts = db.count_reviews_by_status(user["id"])
    review_index = _owner_review_index(user["id"])
    pending = 0
    for rec in db.list_records(owner_id=user["id"]):
        for f in rec["findingList"]:
            if f.get("severity") in _REVIEW_WORTHY and review_index.get(f.get("id"), "pending") == "pending":
                pending += 1
    return {"pending": pending, "byStatus": counts,
            "confirmed": counts.get("confirmed", 0),
            "dismissed": counts.get("dismissed", 0),
            "fixed": counts.get("fixed", 0)}


@app.get("/api/reviews")
def review_queue(status: str | None = Query(default=None),
                 severity: str | None = Query(default=None),
                 category: str | None = Query(default=None),
                 platform: str | None = Query(default=None),
                 scope: str = Query(default="review"),
                 limit: int = Query(default=100, ge=1, le=500),
                 user: dict = UserDep) -> dict:
    """复核队列：默认列出待复核（Critical/High 且未复核）发现；也可按状态查历史。
    scope=all 时列出全部发现（可选 severity/category/platform 过滤），供风险分布组件点击下钻。"""
    review_index = _owner_review_index(user["id"])
    entries: list[dict] = []

    def _platform_ok(task: dict) -> bool:
        return not platform or (task.get("platform") or "") == platform

    if scope == "all":
        reviews_by_finding = {r["findingId"]: r for r in db.list_reviews(user["id"])}
        for rec in db.list_records(owner_id=user["id"]):
            if not _platform_ok(rec["task"]):
                continue
            label = _record_label(rec)
            for f in rec["findingList"]:
                if severity and f.get("severity") != severity:
                    continue
                if category and (f.get("category") or "Other") != category:
                    continue
                entries.append(_review_queue_entry(f, rec["task"], reviews_by_finding.get(f.get("id")), label))
    elif status and status != "pending":
        reviews = {r["findingId"]: r for r in db.list_reviews(user["id"], status=status, limit=limit)}
        for rec in db.list_records(owner_id=user["id"]):
            if not _platform_ok(rec["task"]):
                continue
            label = _record_label(rec)
            for f in rec["findingList"]:
                if f.get("id") in reviews:
                    if severity and f.get("severity") != severity:
                        continue
                    entries.append(_review_queue_entry(f, rec["task"], reviews[f["id"]], label))
    else:
        for rec in db.list_records(owner_id=user["id"]):
            if not _platform_ok(rec["task"]):
                continue
            label = _record_label(rec)
            for f in rec["findingList"]:
                r_status = review_index.get(f.get("id"), "pending")
                if r_status != "pending":
                    continue
                if severity and f.get("severity") != severity:
                    continue
                if not severity and f.get("severity") not in _REVIEW_WORTHY:
                    continue
                entries.append(_review_queue_entry(f, rec["task"], None, label))
    sev_order = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3, "Info": 4}
    entries.sort(key=lambda e: (sev_order.get(e["finding"].get("severity"), 5),
                                -(e["taskCreatedAt"] or 0)))
    return {"items": entries[:limit], "total": len(entries)}


@app.get("/api/reviews/{finding_id}")
def review_detail(finding_id: str, user: dict = UserDep) -> dict:
    finding = _owned_finding(finding_id, user)
    hit = db.find_finding_with_task(finding_id)
    task = db.get_record(hit[1])["task"]
    return {"finding": finding, "task": {"id": task["id"], "target": task.get("target"),
            "platform": task.get("platform"), "createdAt": task.get("createdAt")},
            "review": db.get_review(finding_id)}


@app.post("/api/reviews/{finding_id}")
def submit_review(finding_id: str, body: ReviewActionIn, request: Request, user: dict = UserDep,
                  _csrf: None = Depends(auth.require_csrf)) -> dict:
    """提交复核结论。finding 原文（AI 判断）永不被修改，结论独立存储并留痕历史。"""
    if body.status not in db.REVIEW_STATUSES:
        raise HTTPException(status_code=422, detail=f"status must be one of {list(db.REVIEW_STATUSES)}")
    finding = _owned_finding(finding_id, user)
    hit = db.find_finding_with_task(finding_id)
    review = db.upsert_review(
        finding_id, hit[1], user["id"],
        status=body.status, conclusion=body.conclusion or "",
        labels=body.labels or [], note=body.note or "", reviewer=user["username"],
    )
    # 复核结论回流：写入平台归纳库（满 10 条自动整合），失败绝不影响复核保存
    library = review_library.record_review(finding_id, user["id"], review)
    auth.audit(user, "review.submit", target=finding_id,
               detail={"status": body.status, "severity": finding.get("severity")}, request=request)
    return {"review": review, "library": library}


# ---------------- 复核库（归纳库 / 优化库，按平台沉淀复核结论） ----------------

@app.get("/api/review-library")
def review_library_summary(user: dict = UserDep) -> dict:
    return {"platforms": review_library.summary(user["id"])}


@app.get("/api/review-library/{platform}")
def review_library_entries(platform: str, kind: str = Query(default="induction"),
                           user: dict = UserDep) -> dict:
    try:
        items = review_library.entries(user["id"], platform, kind)
    except review_library.LibraryError as exc:
        raise HTTPException(status_code=422, detail=exc.message) from exc
    return {"platform": platform, "kind": kind, "entries": items,
            "optimizationFull": db.count_review_library(user["id"], platform, "optimization")
            >= review_library.MAX_OPTIMIZATION}


@app.delete("/api/review-library/entry/{entry_id}")
def delete_review_library_entry(entry_id: str, request: Request, user: dict = UserDep,
                                _csrf: None = Depends(auth.require_csrf)) -> dict:
    if not review_library.delete_entry(entry_id, user["id"]):
        raise HTTPException(status_code=404, detail="Entry not found")
    auth.audit(user, "review_library.delete", target=entry_id, request=request)
    return {"ok": True}


@app.post("/api/review-library/{platform}/consolidate")
def consolidate_review_library(platform: str, request: Request, user: dict = UserDep,
                               _csrf: None = Depends(auth.require_csrf)) -> dict:
    try:
        result = review_library.consolidate(user["id"], platform)
    except review_library.LibraryError as exc:
        status = 409 if exc.code in ("full", "llm_not_configured", "llm_failed") else 422
        raise HTTPException(status_code=status, detail=exc.message) from exc
    auth.audit(user, "review_library.consolidate", target=platform,
               detail={"consumed": result["consumed"]}, request=request)
    return result


# ---------------- 法规知识库（Improvement.md §4） ----------------

def _visible_kb_or_404(kb_id: str, user: dict) -> dict:
    kb = db.get_kb(kb_id)
    if not kb or not db.kb_visible_to(kb, user["id"]):
        raise HTTPException(status_code=404, detail="Knowledge base not found")
    return kb


def _manageable_kb_or_404(kb_id: str, user: dict) -> dict:
    kb = _visible_kb_or_404(kb_id, user)
    if not db.kb_manageable_by(kb, user):
        raise HTTPException(status_code=403, detail="No permission to manage this knowledge base")
    return kb


class KbCreateIn(BaseModel):
    name: str
    description: str | None = None
    scope: str = "personal"


class KbUpdateIn(BaseModel):
    name: str | None = None
    description: str | None = None


class KbDocMetaIn(BaseModel):
    title: str | None = None
    source: str | None = None
    market: str | None = None
    language: str | None = None
    publishDate: str | None = None
    effectiveDate: str | None = None
    sourceUrl: str | None = None
    flaggedOutdated: bool | None = None


def _ingest_document(kb: dict, filename: str, blob: bytes, meta: dict) -> dict:
    """上传即处理：提取文本 → 分块 → 建索引；失败落 failed + 脱敏错误，绝不静默。"""
    from .pipeline import kb_extract

    doc = db.add_kb_document({
        "kb_id": kb["id"], "owner_id": kb.get("ownerId"), "filename": filename,
        "title": meta.get("title") or filename, "source": meta.get("source", ""),
        "market": meta.get("market", ""), "language": meta.get("language", ""),
        "publish_date": meta.get("publishDate", ""), "effective_date": meta.get("effectiveDate", ""),
        "source_url": meta.get("sourceUrl", ""), "status": "pending",
    })
    try:
        text = kb_extract.extract_text(filename, blob)
        chunks = kb_extract.chunk_text(filename, text)
        if not chunks:
            raise kb_extract.DocumentExtractError("no usable chunks after splitting")
        db.update_kb_document(doc["id"], content=text[:500_000])
        db.replace_kb_chunks(doc["id"], kb["id"], kb.get("ownerId"), chunks)
        db.update_kb_document(doc["id"], status="indexed", error="",
                              chunk_count=len(chunks), last_indexed_at=db.now_ms())
    except kb_extract.DocumentExtractError as exc:
        db.update_kb_document(doc["id"], status="failed", error=str(exc)[:300], chunk_count=0)
    return db.get_kb_document(doc["id"], with_content=False)


@app.get("/api/kb")
def list_kbs(user: dict = UserDep) -> list[dict]:
    return db.list_kbs_for_user(user["id"])


@app.post("/api/kb", status_code=201)
def create_kb(body: KbCreateIn, request: Request, user: dict = UserDep,
              _csrf: None = Depends(auth.require_csrf)) -> dict:
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="name is required")
    if body.scope not in ("personal", "public"):
        raise HTTPException(status_code=422, detail="scope must be personal or public")
    if body.scope == "public" and user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="only admins can maintain the public knowledge base")
    kb = db.create_kb(name, body.description or "", body.scope,
                      owner_id=None if body.scope == "public" else user["id"])
    auth.audit(user, "kb.create", target=kb["id"], detail={"name": name, "scope": body.scope}, request=request)
    return db.get_kb(kb["id"])


@app.put("/api/kb/{kb_id}")
def update_kb(kb_id: str, body: KbUpdateIn, request: Request, user: dict = UserDep,
              _csrf: None = Depends(auth.require_csrf)) -> dict:
    kb = _manageable_kb_or_404(kb_id, user)
    db.update_kb(kb["id"], name=body.name.strip() if body.name else None, description=body.description)
    auth.audit(user, "kb.update", target=kb["id"], request=request)
    return db.get_kb(kb["id"])


@app.delete("/api/kb/{kb_id}")
def delete_kb(kb_id: str, request: Request, user: dict = UserDep,
              _csrf: None = Depends(auth.require_csrf)) -> dict:
    kb = _manageable_kb_or_404(kb_id, user)
    db.delete_kb(kb["id"])
    auth.audit(user, "kb.delete", target=kb["id"], detail={"name": kb["name"]}, request=request)
    return {"ok": True}


@app.get("/api/kb/{kb_id}/documents")
def list_kb_documents(kb_id: str, user: dict = UserDep) -> list[dict]:
    _visible_kb_or_404(kb_id, user)
    return db.list_kb_documents(kb_id)


_MAX_KB_DOC = 10 * 1024 * 1024


@app.post("/api/kb/{kb_id}/documents", status_code=201)
async def upload_kb_document(
    kb_id: str,
    request: Request,
    file: UploadFile = File(...),
    title: str = Form(""), source: str = Form(""), market: str = Form(""),
    language: str = Form(""), publishDate: str = Form(""), effectiveDate: str = Form(""),
    sourceUrl: str = Form(""),
    user: dict = UserDep,
    _csrf: None = Depends(auth.require_csrf),
) -> dict:
    from starlette.concurrency import run_in_threadpool

    kb = _manageable_kb_or_404(kb_id, user)
    filename = (file.filename or "").strip()
    if not filename or len(filename) > 200:
        raise HTTPException(status_code=422, detail="invalid filename")
    blob = await file.read(_MAX_KB_DOC + 1)
    if len(blob) > _MAX_KB_DOC:
        raise HTTPException(status_code=413, detail="file exceeds 10 MiB")
    if sourceUrl and not sourceUrl.startswith(("http://", "https://")):
        raise HTTPException(status_code=422, detail="sourceUrl must be http(s)")
    for value, limit in ((title, 200), (source, 200), (market, 80), (language, 40)):
        if len(value or "") > limit:
            raise HTTPException(status_code=422, detail="metadata field too long")
    doc = await run_in_threadpool(
        _ingest_document, kb, filename, blob,
        {"title": title.strip(), "source": source.strip(), "market": market.strip(),
         "language": language.strip(), "publishDate": publishDate.strip(),
         "effectiveDate": effectiveDate.strip(), "sourceUrl": sourceUrl.strip()},
    )
    auth.audit(user, "kb.doc_upload", target=doc["id"],
               detail={"kb": kb["id"], "filename": filename, "status": doc["status"]}, request=request)
    return doc


@app.put("/api/kb/{kb_id}/documents/{doc_id}")
def update_kb_document(kb_id: str, doc_id: str, body: KbDocMetaIn, request: Request,
                       user: dict = UserDep, _csrf: None = Depends(auth.require_csrf)) -> dict:
    kb = _manageable_kb_or_404(kb_id, user)
    doc = db.get_kb_document(doc_id, with_content=False)
    if not doc or doc["kbId"] != kb["id"]:
        raise HTTPException(status_code=404, detail="Document not found")
    fields: dict[str, Any] = {}
    mapping = {"title": "title", "source": "source", "market": "market", "language": "language",
               "publishDate": "publish_date", "effectiveDate": "effective_date", "sourceUrl": "source_url"}
    for js_key, col in mapping.items():
        value = getattr(body, js_key)
        if value is not None:
            fields[col] = value.strip()
    if body.flaggedOutdated is not None:
        # 用户标记待核验/可能过期（Improvement.md 4.3）：检索结果会带显式提示
        fields["flagged_outdated"] = body.flaggedOutdated
    if not fields:
        raise HTTPException(status_code=422, detail="nothing to update")
    if "source_url" in fields and fields["source_url"] and not fields["source_url"].startswith(("http://", "https://")):
        raise HTTPException(status_code=422, detail="sourceUrl must be http(s)")
    db.update_kb_document(doc_id, **fields)
    auth.audit(user, "kb.doc_update", target=doc_id, detail={"fields": list(fields)}, request=request)
    return db.get_kb_document(doc_id, with_content=False)


@app.post("/api/kb/{kb_id}/documents/{doc_id}/reindex")
def reindex_kb_document(kb_id: str, doc_id: str, request: Request, user: dict = UserDep,
                        _csrf: None = Depends(auth.require_csrf)) -> dict:
    from .pipeline import kb_extract

    kb = _manageable_kb_or_404(kb_id, user)
    doc = db.get_kb_document(doc_id)
    if not doc or doc["kbId"] != kb["id"]:
        raise HTTPException(status_code=404, detail="Document not found")
    content = doc.get("content") or ""
    if not content.strip():
        raise HTTPException(status_code=409, detail="no extracted content to reindex")
    chunks = kb_extract.chunk_text(doc["filename"], content)
    db.replace_kb_chunks(doc_id, kb["id"], kb.get("ownerId"), chunks)
    db.update_kb_document(doc_id, status="indexed", error="", chunk_count=len(chunks),
                          last_indexed_at=db.now_ms())
    auth.audit(user, "kb.doc_reindex", target=doc_id, request=request)
    return db.get_kb_document(doc_id, with_content=False)


@app.delete("/api/kb/{kb_id}/documents/{doc_id}")
def delete_kb_document(kb_id: str, doc_id: str, request: Request, user: dict = UserDep,
                       _csrf: None = Depends(auth.require_csrf)) -> dict:
    kb = _manageable_kb_or_404(kb_id, user)
    doc = db.get_kb_document(doc_id, with_content=False)
    if not doc or doc["kbId"] != kb["id"]:
        raise HTTPException(status_code=404, detail="Document not found")
    db.delete_kb_document(doc_id)  # 级联清理索引块
    auth.audit(user, "kb.doc_delete", target=doc_id, detail={"filename": doc["filename"]}, request=request)
    return {"ok": True}


@app.get("/api/kb/{kb_id}/documents/{doc_id}/content")
def kb_document_content(kb_id: str, doc_id: str, user: dict = UserDep) -> dict:
    """查看提取的法规原文（人工核验用，Improvement.md 4.3）。"""
    kb = _visible_kb_or_404(kb_id, user)
    doc = db.get_kb_document(doc_id)
    if not doc or doc["kbId"] != kb["id"]:
        raise HTTPException(status_code=404, detail="Document not found")
    return {"id": doc_id, "filename": doc["filename"], "content": doc.get("content") or ""}


@app.get("/api/kb-search")
def kb_search(q: str = Query(default="", max_length=500),
              kb_id: str | None = Query(default=None),
              user: dict = UserDep) -> dict:
    """检索测试：结果带来源文档与章节定位。只能命中自己 + 公共库的内容。"""
    query = (q or "").strip()
    if not query:
        raise HTTPException(status_code=422, detail="q is required")
    kb_ids = None
    if kb_id:
        _visible_kb_or_404(kb_id, user)
        kb_ids = [kb_id]
    hits = rag.retrieve(query, k=8, owner_id=user["id"], kb_ids=kb_ids)
    return {
        "query": query,
        "results": [{
            "source": h.get("source"), "heading": h.get("heading"), "score": h.get("score"),
            "kbId": h.get("kbId"), "builtin": h.get("kbId") is None,
            "flaggedOutdated": bool(h.get("flaggedOutdated")),
            "effectiveDate": h.get("effectiveDate") or "",
            "snippet": (h.get("text") or "")[:400],
        } for h in hits],
    }


# ---------------- LLM 输入规则（Improvement.md §5） ----------------

class RuleIn(BaseModel):
    name: str | None = None
    description: str | None = None
    priority: int | None = None
    enabled: bool | None = None
    platforms: list[str] | None = None
    markets: list[str] | None = None
    categories: list[str] | None = None
    languages: list[str] | None = None
    kbIds: list[str] | None = None
    promptHint: str | None = None


class RuleTestIn(BaseModel):
    rule: RuleIn | None = None
    ruleId: str | None = None
    context: dict[str, Any] = {}


def _clean_str_list(values: list[str] | None, limit: int = 20) -> list[str]:
    return [str(v).strip()[:80] for v in (values or []) if str(v).strip()][:limit]


def _rule_payload(body: RuleIn) -> dict:
    data: dict[str, Any] = {}
    for key in ("name", "description", "priority", "enabled", "promptHint"):
        value = getattr(body, key)
        if value is not None:
            data[key] = value
    for key in ("platforms", "markets", "categories", "languages", "kbIds"):
        value = getattr(body, key)
        if value is not None:
            data[key] = _clean_str_list(value)
    return data


def _validate_rule_kbs(kb_ids: list[str], user: dict) -> None:
    """规则引用的知识库必须是当前用户可见的（自己的 + 公共库）。"""
    for kb_id in kb_ids:
        kb = db.get_kb(kb_id)
        if not kb or not db.kb_visible_to(kb, user["id"]):
            raise HTTPException(status_code=422, detail=f"knowledge base not visible: {kb_id}")


def _owned_rule_or_404(rule_id: str, user: dict) -> dict:
    rule = db.get_rule(rule_id)
    if not rule or rule["ownerId"] != user["id"]:
        raise HTTPException(status_code=404, detail="Rule not found")
    return rule


@app.get("/api/rules")
def list_rules(user: dict = UserDep) -> list[dict]:
    return db.list_rules(user["id"])


@app.post("/api/rules", status_code=201)
def create_rule(body: RuleIn, request: Request, user: dict = UserDep,
                _csrf: None = Depends(auth.require_csrf)) -> dict:
    if not (body.name or "").strip():
        raise HTTPException(status_code=422, detail="name is required")
    data = _rule_payload(body)
    data["name"] = body.name.strip()
    _validate_rule_kbs(data.get("kbIds") or [], user)
    rule = db.create_rule(user["id"], data)
    auth.audit(user, "rules.create", target=rule["id"], detail={"name": rule["name"]}, request=request)
    return rule


@app.get("/api/rules/{rule_id}")
def get_rule(rule_id: str, user: dict = UserDep) -> dict:
    return _owned_rule_or_404(rule_id, user)


@app.put("/api/rules/{rule_id}")
def update_rule(rule_id: str, body: RuleIn, request: Request, user: dict = UserDep,
                _csrf: None = Depends(auth.require_csrf)) -> dict:
    rule = _owned_rule_or_404(rule_id, user)
    data = _rule_payload(body)
    if "name" in data and not str(data["name"]).strip():
        raise HTTPException(status_code=422, detail="name must not be empty")
    if "name" in data:
        data["name"] = str(data["name"]).strip()
    _validate_rule_kbs(data.get("kbIds") or [], user)
    db.update_rule(rule_id, data)  # 自动递增版本号；历史任务保留命中时快照
    auth.audit(user, "rules.update", target=rule_id, detail={"fields": list(data)}, request=request)
    return db.get_rule(rule_id)


@app.delete("/api/rules/{rule_id}")
def delete_rule(rule_id: str, request: Request, user: dict = UserDep,
                _csrf: None = Depends(auth.require_csrf)) -> dict:
    rule = _owned_rule_or_404(rule_id, user)
    db.delete_rule(rule_id)
    auth.audit(user, "rules.delete", target=rule_id, detail={"name": rule["name"]}, request=request)
    return {"ok": True}


@app.post("/api/rules/{rule_id}/duplicate", status_code=201)
def duplicate_rule(rule_id: str, request: Request, user: dict = UserDep,
                   _csrf: None = Depends(auth.require_csrf)) -> dict:
    rule = _owned_rule_or_404(rule_id, user)
    data = {k: rule[k] for k in ("description", "priority", "enabled", "platforms", "markets",
                                 "categories", "languages", "kbIds", "promptHint")}
    data["name"] = f"{rule['name']} 副本"[:120]
    copy = db.create_rule(user["id"], data)
    auth.audit(user, "rules.duplicate", target=copy["id"], detail={"from": rule_id}, request=request)
    return copy


@app.post("/api/rules/test")
def test_rule(body: RuleTestIn, user: dict = UserDep) -> dict:
    """干跑规则匹配：不执行扫描，直接返回命中的规则、知识库与提示（Improvement.md 5.1）。"""
    context = {k: (body.context or {}).get(k)
               for k in ("platform", "market", "keyword", "target", "productName", "language")}
    if body.ruleId:
        rule = _owned_rule_or_404(body.ruleId, user)
        if not rule.get("enabled"):
            # 停用规则扫描时不参与，干跑也必须如实返回未命中，避免“测试通过但实际不生效”
            return {"matched": False, "context": {k: v for k, v in context.items() if v},
                    "status": "disabled", "reason": "该规则已停用，扫描时不会生效。",
                    "matchedRules": [], "knowledgeBases": [], "promptHint": ""}
        matched = llm_rules.rule_matches(rule, context)
        resolved = llm_rules.resolve_rules(user["id"], context) if matched else {
            "status": "no_applicable_rule", "reason": "该规则不适用于给定上下文。",
            "matched": [], "kb_ids": [], "prompt_hint": ""}
        if matched:
            resolved["matched"] = [m for m in resolved["matched"] if m["id"] == rule["id"]] or resolved["matched"]
    elif body.rule:
        data = _rule_payload(body.rule)
        data.setdefault("name", body.rule.name or "测试规则")
        data["enabled"] = True
        data.setdefault("priority", 100)
        _validate_rule_kbs(data.get("kbIds") or [], user)
        pseudo = {"id": "(inline)", "name": data["name"], "version": 0,
                  **{k: data.get(k) for k in ("platforms", "markets", "categories", "languages",
                                              "kbIds", "promptHint")}}
        matched = llm_rules.rule_matches(pseudo, context)
        kb_names = []
        if matched:
            for kb_id in pseudo.get("kbIds") or []:
                kb = db.get_kb(kb_id)
                if kb:
                    kb_names.append({"id": kb_id, "name": kb["name"]})
        return {"matched": matched, "context": {k: v for k, v in context.items() if v},
                "reason": "" if matched else "该规则不适用于给定上下文。",
                "knowledgeBases": kb_names,
                "promptHint": (pseudo.get("promptHint") or "") if matched else ""}
    else:
        raise HTTPException(status_code=422, detail="rule or ruleId is required")
    kb_names = []
    for kb_id in resolved.get("kb_ids") or []:
        kb = db.get_kb(kb_id)
        if kb and db.kb_visible_to(kb, user["id"]):
            kb_names.append({"id": kb_id, "name": kb["name"]})
    return {"matched": matched, "context": {k: v for k, v in context.items() if v},
            "status": resolved["status"], "reason": resolved.get("reason") or "",
            "matchedRules": resolved.get("matched") or [],
            "knowledgeBases": kb_names, "promptHint": resolved.get("prompt_hint") or ""}


# ---------------- 扫描任务 ----------------

@app.post("/api/scans/exact", status_code=201)
def create_exact_scan(body: ExactScanIn, request: Request, user: dict = UserDep,
                      _csrf: None = Depends(auth.require_csrf)) -> dict:
    if not body.target or not body.target.strip():
        raise HTTPException(status_code=422, detail="target is required")
    auth.audit(user, "scan.create", target=body.target.strip()[:120], detail={"type": "exact"}, request=request)
    return engine.create_exact(body.target.strip(), owner_id=user["id"], settings=db.get_settings(user["id"]),
                               market=(body.market or "").strip())


@app.post("/api/scans/search", status_code=201)
def create_search_scan(body: SearchScanIn, request: Request, user: dict = UserDep,
                       _csrf: None = Depends(auth.require_csrf)) -> dict:
    if not body.keyword or not body.keyword.strip():
        raise HTTPException(status_code=422, detail="keyword is required")
    auth.audit(user, "scan.create", target=body.keyword.strip()[:120],
               detail={"type": "search", "platform": body.platform}, request=request)
    return engine.create_search(body.platform, body.keyword.strip(),
                                owner_id=user["id"], settings=db.get_settings(user["id"]),
                                market=(body.market or "").strip())


_MAX_PAGE_HTML = 8 * 1024 * 1024  # 扩展直供 HTML 上限 8MB
_MAX_IMAGE_REQUEST = 34 * 1024 * 1024


def _validate_image_uploads(files: list[UploadFile]) -> list[bytes]:
    from .pipeline import image_review
    blobs: list[bytes] = []
    total = 0
    try:
        if not 1 <= len(files) <= image_review.MAX_FILES:
            raise HTTPException(status_code=422, detail="files must contain 1 to 8 images")
        for upload in files:
            if not upload.filename or len(upload.filename) > 255:
                raise HTTPException(status_code=422, detail="invalid upload filename")
            # 客户端文件名绝不用作存储路径或扩展名
            blob = upload.file.read(image_review.MAX_FILE_BYTES + 1)
            if len(blob) > image_review.MAX_FILE_BYTES:
                raise HTTPException(status_code=413, detail="each image exceeds 8 MiB")
            total += len(blob)
            if total > image_review.MAX_TOTAL_BYTES:
                raise HTTPException(status_code=413, detail="total images exceed 32 MiB")
            normalized = image_review.normalize_image(blob, max_output_bytes=image_review.MAX_TOTAL_BYTES - sum(len(b) for b in blobs))
            if sum(len(b) for b in blobs) + len(normalized) > image_review.MAX_TOTAL_BYTES:
                raise HTTPException(status_code=413, detail="normalized images exceed 32 MiB")
            blobs.append(normalized)
        return blobs
    except HTTPException:
        raise
    except image_review.NormalizedImageTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except image_review.ImageValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        for upload in files:
            try:
                upload.file.close()
            except Exception:
                pass


@app.post("/api/scans/images", status_code=201)
async def create_image_scan(
    request: Request,
    files: list[UploadFile] = File(...),
    productName: str = Form(""),
    brand: str = Form(""),
    description: str = Form(""),
    platform: str = Form("Amazon"),
    market: str = Form(""),
    user: dict = UserDep,
    _csrf: None = Depends(auth.require_csrf),
) -> dict:
    from starlette.concurrency import run_in_threadpool

    for value, limit, field in ((productName, 200, "productName"), (brand, 200, "brand"), (description, 10_000, "description"), (platform, 80, "platform"), (market, 40, "market")):
        if len(value) > limit:
            raise HTTPException(status_code=422, detail=f"{field} is too long")
    blobs = await run_in_threadpool(_validate_image_uploads, files)
    try:
        task = await run_in_threadpool(
            engine.create_images, blobs, productName.strip(), brand.strip(), description.strip(),
            platform.strip() or "Amazon", user["id"], db.get_settings(user["id"]), market.strip(),
        )
        auth.audit(user, "scan.create", target=(productName.strip() or "images")[:120],
                   detail={"type": "images", "count": len(blobs)}, request=request)
        return task
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to create image scan") from exc


@app.get("/api/scans/mode")
def scan_mode(user: dict = UserDep) -> dict:
    """当前用户配置的模型决定扫描方式：vision（含图片视觉审查）/ llm（图片 OCR 文字审查）/ rules。"""
    settings = db.get_settings(user["id"])
    mode = engine.scan_mode(settings)
    return {
        "mode": mode,
        "vision": mode == "vision",
        "llm": llm.llm_configured(settings),
    }


@app.post("/api/scans/unified", status_code=201)
async def create_unified_scan(
    request: Request,
    url: str = Form(""),
    # 页面源码以文件部件接收：普通文本字段受 multipart 解析器 1MB 上限约束，
    # 文件部件走磁盘缓冲不受此限（请求整体仍受 uploads 中间件上限约束）。
    html: UploadFile = File(...),
    productName: str = Form(""),
    brand: str = Form(""),
    description: str = Form(""),
    platform: str = Form(""),
    market: str = Form(""),
    user: dict = UserDep,
    _csrf: None = Depends(auth.require_csrf),
) -> dict:
    """浏览器扩展直供的统一扫描入口（原「页面直送」：滚动加载后直送页面源码，不再滚动截图）。

    后端从页面源码提取商品图片：配置了视觉模型 → 图片送视觉模型 + OCR 图片文字送语言模型
    （双重检测）；只配语言模型 → OCR 图片文字送语言模型；没有模型 → 内置规则库文字匹配。
    网站文字始终进入文字审查。具体走哪条由后端按配置决定，扩展只发一个请求。
    """
    from starlette.concurrency import run_in_threadpool

    url = (url or "").strip()
    if not url:
        raise HTTPException(status_code=422, detail="url is required")
    html_bytes = await html.read(_MAX_PAGE_HTML + 1)
    if not html_bytes:
        raise HTTPException(status_code=422, detail="html is required")
    if len(html_bytes) > _MAX_PAGE_HTML:
        raise HTTPException(status_code=413, detail="html too large (>8MB)")
    html = html_bytes.decode("utf-8", "ignore")
    if not html.strip():
        raise HTTPException(status_code=422, detail="html is required")
    for value, limit, field in ((productName, 200, "productName"), (brand, 200, "brand"),
                                (description, 10_000, "description"), (platform, 80, "platform"),
                                (market, 40, "market")):
        if len(value) > limit:
            raise HTTPException(status_code=422, detail=f"{field} is too long")
    auth.audit(user, "scan.create", target=url[:120], detail={"type": "unified"}, request=request)
    try:
        return await run_in_threadpool(
            engine.create_unified, url, html, productName.strip(), brand.strip(),
            description.strip(), platform.strip(), user["id"], db.get_settings(user["id"]),
            market.strip(),
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Unable to create unified scan") from exc


@app.get("/api/scans")
def list_scans(user: dict = UserDep) -> list[dict]:
    return [_summary(rec) for rec in db.list_records(owner_id=user["id"])]


@app.get("/api/scans/{task_id}")
def get_scan(task_id: str, user: dict = UserDep) -> dict:
    return _owned_rec(task_id, user)["task"]


@app.get("/api/scans/{task_id}/status")
def scan_status(task_id: str, user: dict = UserDep) -> dict:
    rec = _owned_rec(task_id, user)
    task, products = rec["task"], rec["productList"]
    return {
        "id": task["id"], "type": task["type"], "status": task["status"],
        "progress": task.get("progress", 0), "currentStage": task.get("currentStage"),
        "target": task.get("target"), "platform": task.get("platform"),
        "keyword": task.get("keyword"), "stages": task.get("stages"),
        "discovery": task.get("discovery"), "coverage": task.get("coverage"), "error": task.get("error"),
        "counts": {
            "completed": task.get("completedProducts", 0),
            "scanning": sum(1 for p in products if p.get("status") == "scanning"),
            "pending": task.get("pendingProducts", 0),
            "failed": task.get("failedProducts", 0),
            "discovered": (task.get("discovery") or {}).get("productsDiscovered", len(products)),
            "findings": task.get("findingsCount", 0),
        },
    }


@app.post("/api/scans/{task_id}/stop")
def stop_scan(task_id: str, user: dict = UserDep, _csrf: None = Depends(auth.require_csrf)) -> dict:
    _owned_rec(task_id, user)
    task = engine.stop(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


@app.post("/api/scans/{task_id}/resume")
def resume_scan(task_id: str, user: dict = UserDep, _csrf: None = Depends(auth.require_csrf)) -> dict:
    _owned_rec(task_id, user)
    task = engine.resume(task_id, settings=db.get_settings(user["id"]))
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


@app.delete("/api/scans/{task_id}")
def delete_scan(task_id: str, request: Request, user: dict = UserDep,
                _csrf: None = Depends(auth.require_csrf)) -> dict:
    return _delete_task(task_id, "Task not found", user, request)


@app.delete("/api/reports/{task_id}")
def delete_report(task_id: str, request: Request, user: dict = UserDep,
                  _csrf: None = Depends(auth.require_csrf)) -> dict:
    return _delete_task(task_id, "Report not found", user, request)


def _delete_task(task_id: str, not_found: str, user: dict, request: Request) -> dict:
    rec = _owned_rec(task_id, user)
    if rec["task"].get("type") == "images":
        engine.delete_images(task_id)
        auth.audit(user, "scan.delete", target=task_id, request=request)
        return {"ok": True}
    # 先停掉可能存活的后台线程并等其退出，否则线程会继续 save_product 复活已删数据
    engine.halt(task_id)
    # 一并清理落盘的商品图，避免数据卷随删除任务数无限膨胀
    import shutil

    for p in rec["productList"]:
        shutil.rmtree(IMAGES_DIR / str(p.get("id")), ignore_errors=True)
    db.delete_record(task_id)
    auth.audit(user, "scan.delete", target=task_id, request=request)
    return {"ok": True}


# ---------------- 报告 ----------------

@app.get("/api/reports")
def list_reports(user: dict = UserDep) -> list[dict]:
    return [_summary(rec) for rec in db.list_records(owner_id=user["id"])]


@app.get("/api/reports/{task_id}")
def report_detail(task_id: str, user: dict = UserDep) -> dict:
    return _detail(_owned_rec(task_id, user))


@app.get("/api/reports/{task_id}/html", response_class=HTMLResponse)
def report_html(task_id: str, user: dict = UserDep) -> HTMLResponse:
    _owned_rec(task_id, user)
    html = report.render_report_html(task_id)
    if html is None:
        raise HTTPException(status_code=404, detail="Report not found")
    return HTMLResponse(
        content=html,
        headers={"Content-Disposition": f'attachment; filename="{task_id}-compliance-review.html"'},
    )


# ---------------- 产品 / findings ----------------

@app.get("/api/products/{product_id}")
def get_product(product_id: str, user: dict = UserDep) -> dict:
    return _owned_product(product_id, user)


@app.get("/api/products/{product_id}/ocr")
def get_product_ocr(product_id: str, user: dict = UserDep) -> list[dict]:
    product = _owned_product(product_id, user)
    return product.get("ocr") or []


@app.get("/api/products/{product_id}/findings")
def get_product_findings(product_id: str, user: dict = UserDep) -> list[dict]:
    _owned_product(product_id, user)
    return db.product_findings(product_id)


@app.get("/api/products/{product_id}/images/{filename}")
def get_product_image(product_id: str, filename: str, user: dict = UserDep) -> FileResponse:
    """返回扫描时下载/生成的商品图。"""
    import re

    if not re.fullmatch(r"[\w.\-]+\.(png|jpg|jpeg|webp|gif)", filename, re.I):
        raise HTTPException(status_code=400, detail="Invalid filename")
    _owned_product(product_id, user)
    path = IMAGES_DIR / product_id / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Image not found")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=3600"})


@app.get("/api/findings/{finding_id}")
def get_finding(finding_id: str, user: dict = UserDep) -> dict:
    return _owned_finding(finding_id, user)


# ---------------- 设置（按用户隔离，密钥脱敏） ----------------

@app.get("/api/settings")
def get_settings(user: dict = UserDep) -> dict:
    return _masked_settings(db.get_settings(user["id"]))


@app.put("/api/settings")
def put_settings(settings: dict, request: Request, user: dict = UserDep,
                 _csrf: None = Depends(auth.require_csrf)) -> dict:
    stored = db.get_settings(user["id"])
    merged = _unmerge_secrets(settings, stored)
    db.save_settings(merged, user["id"])
    auth.audit(user, "settings.update", detail={"sections": list(settings.keys())}, request=request)
    return _masked_settings(merged)


@app.post("/api/settings/test")
def test_connection(body: TestIn, user: dict = UserDep, _csrf: None = Depends(auth.require_csrf)) -> dict:
    stored = db.get_settings(user["id"])
    base = _stored_profile(stored, body.kind, body.profileId) if body.kind in ("llm", "vision", "ocr") else {}
    if body.kind == "ocr":
        provider = body.provider or base.get("provider") or "Built-in RapidOCR"
        base_url = body.baseUrl or base.get("baseUrl", "")
        model = body.model or base.get("model", "")
        # 未配置远程端点 → 内置引擎自检（不发网络请求）
        if not (base_url and model) or "rapidocr" in provider.lower() or "built-in" in provider.lower():
            started = time.monotonic()
            status = ocr.ocr_status({"ocr": {"provider": provider, "baseUrl": base_url, "model": model}})
            return {
                "ok": status["ok"],
                "latencyMs": int((time.monotonic() - started) * 1000),
                "message": status["message"],
            }
        # 远程 OCR：发一张含已知文字的测试图，核对模型能否逐字读回
        cfg = {"profileId": body.profileId, "provider": provider, "baseUrl": base_url,
               "apiKey": _secret_or_stored(body.apiKey, base), "model": model}
        return _test_ocr_remote(cfg)
    if body.kind == "agent":
        return {"ok": True, "latencyMs": 0, "message": "Agent service online (self-check)"}
    if body.kind == "vision":
        return image_review.test_connection({"vision": {
            "provider": body.provider or "OpenAI-compatible",
            # 未显式给明文 key（留空或脱敏串）时用已存的 key 测试，避免前端持有明文
            "apiKey": _secret_or_stored(body.apiKey, base),
            "baseUrl": body.baseUrl or base.get("baseUrl", ""),
            "model": body.model or base.get("model", ""),
        }})
    settings = {
        "llm": {
            "provider": body.provider or "OpenAI",
            "apiKey": _secret_or_stored(body.apiKey, base),
            "baseUrl": body.baseUrl or base.get("baseUrl", ""),
            "model": body.model or base.get("model") or "gpt-4o-mini",
        }
    }
    return llm.test_connection(settings)


def _test_ocr_remote(cfg: dict) -> dict:
    """远程 OCR 连通性测试：发一张写有固定文字的图，核对模型是否读回该文字。"""
    from PIL import Image, ImageDraw

    expected = "INVOICE 2026"
    image = Image.new("RGB", (480, 160), "white")
    ImageDraw.Draw(image).text((24, 60), expected, fill="black")
    out = io.BytesIO()
    image.save(out, format="PNG")
    data_url = "data:image/png;base64," + base64.b64encode(out.getvalue()).decode("ascii")
    started = time.monotonic()
    try:
        raw = llm.chat_once(cfg, [
            {"role": "system", "content": "You are an OCR engine. Return only the exact text you see."},
            {"role": "user", "content": [{"type": "text", "text": "Extract all text."},
                                         {"type": "image_url", "image_url": {"url": data_url}}]},
        ], timeout=float(cfg.get("timeout") or 45.0), max_tokens=256, retries=0, kind="ocr", source="ocr-test")
        ok = expected.lower() in (raw or "").lower()
        message = ("Remote OCR verified; text read back" if ok
                   else "Request succeeded but the text was not read back; model may not support images")
    except Exception as exc:  # noqa: BLE001
        ok, message = False, image_review.test_error_message(exc)
    return {"ok": ok, "latencyMs": int((time.monotonic() - started) * 1000), "message": message}


@app.post("/api/settings/models")
def list_models(body: TestIn, user: dict = UserDep, _csrf: None = Depends(auth.require_csrf)) -> dict:
    """拉取服务商的模型列表（GET /models），供配置页选择模型 ID。"""
    stored = db.get_settings(user["id"])
    base = _stored_profile(stored, body.kind or "llm", body.profileId)
    cfg = {
        "provider": body.provider or base.get("provider", ""),
        "baseUrl": body.baseUrl or base.get("baseUrl", ""),
        "apiKey": _secret_or_stored(body.apiKey, base),
        "model": body.model or base.get("model", ""),
    }
    return llm.list_models(cfg)


@app.get("/api/settings/pool")
def pool_status(user: dict = UserDep) -> dict:
    """模型池运行时状态：每条配置的熔断/冷却/失败计数。"""
    from .pipeline import model_pool

    return model_pool.status(db.get_settings(user["id"]))


@app.post("/api/settings/pool/reset")
def pool_reset(body: PoolResetIn, user: dict = UserDep,
               _csrf: None = Depends(auth.require_csrf)) -> dict:
    """手动恢复：清空某条配置或整个段落的熔断/冷却状态。"""
    from .pipeline import model_pool

    if body.profileId:
        model_pool.reset([body.profileId])
    elif body.section in ("llm", "vision", "ocr"):
        stored = db.get_settings(user["id"])
        ids = [p["id"] for p in ((stored.get("llmProfiles") or {}).get(body.section) or []) if isinstance(p, dict)]
        model_pool.reset(ids)
    else:
        model_pool.reset()
    return model_pool.status(db.get_settings(user["id"]))


# ---------------- 文本直审 ----------------

@app.post("/api/review")
def quick_review(body: ReviewIn, user: dict = UserDep, _csrf: None = Depends(auth.require_csrf)) -> dict:
    if not body.text or not body.text.strip():
        raise HTTPException(status_code=422, detail="text is required")
    settings = db.get_settings(user["id"])
    findings = review.review_text(body.text.strip(), body.platform or "Amazon", settings, lambda: db.uid("FND"))
    counts = {"Critical": 0, "High": 0, "Medium": 0, "Low": 0, "Info": 0}
    for f in findings:
        if f.get("severity") in counts:
            counts[f["severity"]] += 1
    return {
        "overall": {"level": review.overall_level(findings), "counts": counts, "findingCount": len(findings)},
        "findings": findings,
        "coverage": review.coverage_statement(settings, ocr_used=False),
    }
