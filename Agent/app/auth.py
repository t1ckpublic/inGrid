"""认证与多用户：密码哈希、会话、登录限流、CSRF、FastAPI 依赖。

设计要点（Improvement.md 1.3 / 1.4）：
- 密码只存 PBKDF2-HMAC-SHA256 哈希（stdlib，无新依赖），禁止明文。
- 会话为 HttpOnly + SameSite=Lax Cookie；所有写请求校验 X-CSRF-Token。
- 登录失败按 用户名+IP 限流（5 次失败锁 5 分钟），不泄露账号是否存在。
- 首个管理员在启动时引导创建：取环境变量 ADMIN_USERNAME / ADMIN_PASSWORD；
  ADMIN_PASSWORD 必须由部署者显式指定，缺失时不创建任何账号并打出醒目告警
  （绝不生成随机密码——凭据只能来自部署者本人）。
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import secrets
import threading
import time
from typing import Any

from fastapi import HTTPException, Request, Response

from . import db

log = logging.getLogger("auth")

_PBKDF2_ITERATIONS = 260_000
_SESSION_TTL_S = 7 * 86400
SESSION_COOKIE = "ingrid_sid"
CSRF_HEADER = "x-csrf-token"

# ---------------- 密码哈希 ----------------


def hash_password(password: str, salt: bytes | None = None) -> tuple[str, str]:
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return salt.hex(), digest.hex()


def verify_password(password: str, salt_hex: str, hash_hex: str) -> bool:
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    _, candidate = hash_password(password, salt)
    return hmac.compare_digest(candidate, hash_hex)


# ---------------- 登录限流（内存实现，进程级） ----------------

_attempts: dict[str, list[float]] = {}
_attempts_lock = threading.Lock()
_MAX_FAILURES = 5
_WINDOW_S = 300.0
_LOCKOUT_S = 300.0


def _rate_key(username: str, ip: str) -> str:
    return f"{username.lower()}|{ip}"


def check_login_rate(username: str, ip: str) -> None:
    """失败次数超限则 429。成功登录后应调用 reset_login_rate。"""
    key = _rate_key(username, ip)
    now = time.monotonic()
    with _attempts_lock:
        fails = [t for t in _attempts.get(key, []) if now - t < _WINDOW_S]
        _attempts[key] = fails
        if len(fails) >= _MAX_FAILURES and now - fails[0] < _LOCKOUT_S:
            raise HTTPException(status_code=429, detail="Too many failed attempts, try again later")


def record_login_failure(username: str, ip: str) -> None:
    key = _rate_key(username, ip)
    with _attempts_lock:
        _attempts.setdefault(key, []).append(time.monotonic())


def reset_login_rate(username: str, ip: str) -> None:
    with _attempts_lock:
        _attempts.pop(_rate_key(username, ip), None)


# ---------------- 会话 ----------------


def create_session(response: Response, user_id: str, ip: str, user_agent: str) -> dict:
    session = {
        "id": secrets.token_urlsafe(32),
        "csrf": secrets.token_urlsafe(24),
    }
    db.save_session(session["id"], user_id, session["csrf"], int(time.time()) + _SESSION_TTL_S, ip, user_agent)
    response.set_cookie(
        SESSION_COOKIE, session["id"],
        max_age=_SESSION_TTL_S, httponly=True, samesite="lax", path="/",
        # 生产 HTTPS 部署时应加 secure=True（由反向代理终止 TLS 时通过环境变量控制）
        secure=os.environ.get("SESSION_COOKIE_SECURE", "").lower() in ("1", "true"),
    )
    return session


def destroy_session(request: Request, response: Response) -> None:
    sid = request.cookies.get(SESSION_COOKIE)
    if sid:
        db.delete_session(sid)
    response.delete_cookie(SESSION_COOKIE, path="/")


def _session_from_request(request: Request) -> dict | None:
    sid = request.cookies.get(SESSION_COOKIE)
    if not sid:
        return None
    return db.get_valid_session(sid, int(time.time()))


# ---------------- FastAPI 依赖 ----------------


def _user_by_bearer(request: Request) -> dict | None:
    """浏览器扩展等跨站客户端：Authorization: Bearer <token>。
    只存令牌哈希；Bearer 非 Cookie 凭证，天然免疫 CSRF，无需再校验 CSRF Token。"""
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        return None
    token = header[7:].strip()
    if not token:
        return None
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    user = db.get_user_by_token_hash(digest)
    if user and user.get("status") == "active":
        request.state.bearer_auth = True
        return user
    return None


def current_user(request: Request) -> dict:
    """Bearer 令牌优先，其次会话 Cookie；均未通过 401。"""
    user = _user_by_bearer(request)
    if user:
        request.state.user = user
        return user
    session = _session_from_request(request)
    if not session:
        raise HTTPException(status_code=401, detail="Not authenticated")
    user = db.get_user(session["user_id"])
    if not user or user.get("status") != "active":
        raise HTTPException(status_code=401, detail="Account unavailable")
    request.state.session = session
    request.state.user = user
    return user


def require_csrf(request: Request) -> None:
    """写请求（非 GET/HEAD/OPTIONS）必须带匹配会话的 X-CSRF-Token；Bearer 凭证豁免。"""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    # 不能依赖 current_user 先执行（FastAPI 依赖求值顺序不保证）：
    # 浏览器扩展带 Bearer 时浏览器还会自动附带站点 Cookie，
    # 若只看 request.state.bearer_auth 会在 require_csrf 先跑时误判为纯会话请求。
    if getattr(request.state, "bearer_auth", False) or _user_by_bearer(request) is not None:
        return
    session = getattr(request.state, "session", None) or _session_from_request(request)
    if not session:
        raise HTTPException(status_code=401, detail="Not authenticated")
    token = request.headers.get(CSRF_HEADER, "")
    if not token or not hmac.compare_digest(token, session["csrf"]):
        raise HTTPException(status_code=403, detail="CSRF token missing or invalid")


def require_admin(user: dict) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin role required")
    return user


# ---------------- 引导创建首个管理员 ----------------


def bootstrap_admin() -> None:
    if db.count_users() > 0:
        return
    username = os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin"
    password = os.environ.get("ADMIN_PASSWORD", "").strip()
    if not password:
        # 绝不生成随机密码：凭据必须由部署者显式指定。
        # 不创建账号、服务照常启动，日志给出明确指引，设好环境变量重启即可。
        log.warning(
            "No admin user exists and ADMIN_PASSWORD is not set. "
            "Set ADMIN_USERNAME / ADMIN_PASSWORD and restart to create the first admin; "
            "until then no one can log in."
        )
        return
    salt, digest = hash_password(password)
    db.create_user(username=username, password_hash=digest, salt=salt, role="admin")
    log.info("bootstrap admin user '%s' ready", username)


# ---------------- 审计 ----------------


def audit(actor: dict | None, action: str, target: str = "", detail: Any = None, request: Request | None = None) -> None:
    """关键操作审计。detail 写入前做密钥脱敏，禁止把密码/令牌/密钥写进日志。"""
    safe = _redact(detail)
    db.add_audit_log(
        actor_id=(actor or {}).get("id"),
        action=action,
        target=str(target)[:200],
        detail=safe,
        ip=(request.client.host if request and request.client else ""),
    )


_SECRET_KEYS = ("apikey", "api_key", "password", "token", "secret", "cookie", "authorization")


def _redact(value: Any, depth: int = 0) -> Any:
    if depth > 6:
        return "…"
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            out[k] = "******" if any(s in str(k).lower() for s in _SECRET_KEYS) else _redact(v, depth + 1)
        return out
    if isinstance(value, list):
        return [_redact(v, depth + 1) for v in value[:50]]
    if isinstance(value, str) and len(value) > 500:
        return value[:500] + "…"
    return value
