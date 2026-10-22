"""SSRF 防护（Improvement.md 1.5）：协议白名单 + DNS 解析校验 + 逐跳重定向检查 + 响应限制。

策略：
- 仅允许 http/https；主机名先做格式校验，再做 DNS 解析，所有解析出的 IP
  都必须是公网地址（拒绝回环/私网/链路本地/组播/保留/未指定，含 169.254.169.254
  云元数据服务所在的链路本地段）。
- 重定向不交给 httpx 自动跟随：逐跳校验 Location 的协议与目标 IP，
  不允许通过恶意 URL 或重定向绕过检查；最多 3 跳。
- 响应体按字节上限截断读取，避免大包拖垮内存。
- 开发/演示环境确需访问内网（如本地 demo 商品页）时，设 SSRF_ALLOW_PRIVATE=1
  显式放开；生产绝不应开启。

已知边界：校验在连接前解析 DNS，存在 TOCTOU/DNS rebinding 理论窗口；
彻底消除需要出站代理或连接级 IP 固定，部署侧可再加出站访问控制（见 Improvement.md 1.5）。
"""
from __future__ import annotations

import ipaddress
import logging
import os
import socket
from urllib.parse import urlparse

import httpx

from ..config import HTTP_TIMEOUT, USER_AGENT

log = logging.getLogger("ssrf")

MAX_REDIRECTS = 3
MAX_BODY_BYTES = 6 * 1024 * 1024  # 页面 HTML 上限 6MB
MAX_IMAGE_BYTES = 12 * 1024 * 1024

_ALLOW_PRIVATE = os.environ.get("SSRF_ALLOW_PRIVATE", "").lower() in ("1", "true", "yes")


class SSRFError(Exception):
    """目标地址未通过出站安全检查。"""


def _blocked_ip(ip: ipaddress._BaseAddress) -> bool:
    return (
        ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
        or ip.is_reserved or ip.is_unspecified
    )


def _check_host(host: str) -> None:
    """解析主机名并校验全部 IP；失败抛 SSRFError。"""
    if _ALLOW_PRIVATE:
        return
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise SSRFError(f"DNS resolution failed for {host}") from exc
    ips = {info[4][0] for info in infos}
    if not ips:
        raise SSRFError(f"DNS resolution returned no addresses for {host}")
    for raw in ips:
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError as exc:
            raise SSRFError(f"Invalid resolved address for {host}") from exc
        if _blocked_ip(ip):
            raise SSRFError(f"Access to non-public address is blocked ({host})")


def validate_outbound_url(url: str) -> str:
    """校验并规范化出站 URL；不合法抛 SSRFError。"""
    url = (url or "").strip()
    if not url:
        raise SSRFError("Empty URL")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise SSRFError(f"Scheme not allowed: {parsed.scheme or '(none)'}")
    host = parsed.hostname or ""
    if not host:
        raise SSRFError("Missing host")
    # 用户info（http://user@host）容易掩盖真实目标，直接拒绝
    if parsed.username or parsed.password:
        raise SSRFError("Credentials in URL are not allowed")
    _check_host(host)
    return url


def _read_limited(resp: httpx.Response, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    for chunk in resp.iter_bytes(64 * 1024):
        total += len(chunk)
        if total > max_bytes:
            raise SSRFError(f"Response exceeds {max_bytes} bytes")
        chunks.append(chunk)
    return b"".join(chunks)


def _request_checked(url: str, timeout: float, max_bytes: int) -> bytes:
    """逐跳校验地 GET，返回响应体字节。"""
    current = validate_outbound_url(url)
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8"}
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False, headers=headers) as client:
            for _hop in range(MAX_REDIRECTS + 1):
                resp = client.get(current)
                if resp.is_redirect:
                    location = resp.headers.get("location", "")
                    if not location:
                        raise SSRFError("Redirect without Location header")
                    # 相对跳转先归一，再完整校验下一跳
                    current = validate_outbound_url(str(httpx.URL(current).join(location)))
                    continue
                if resp.status_code >= 400:
                    from .fetch import FetchError  # 避免循环导入：调用方统一按 FetchError 处理
                    raise FetchError(f"HTTP {resp.status_code}")
                return _read_limited(resp, max_bytes)
    except httpx.HTTPError as exc:
        from .fetch import FetchError
        raise FetchError(f"{type(exc).__name__}: {exc}") from exc
    raise SSRFError(f"Too many redirects (>{MAX_REDIRECTS})")


def fetch_text_checked(url: str, timeout: float = HTTP_TIMEOUT, max_bytes: int = MAX_BODY_BYTES) -> str:
    """SSRF 校验后的页面抓取，返回解码文本。"""
    body = _request_checked(url, timeout, max_bytes)
    # httpx 的编码探测在流式读取后不可用；按 utf-8 优先、回退 latin-1
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        return body.decode("latin-1", errors="replace")


def fetch_bytes_checked(url: str, timeout: float = HTTP_TIMEOUT, max_bytes: int = MAX_IMAGE_BYTES) -> bytes:
    return _request_checked(url, timeout, max_bytes)
