"""TOTP（RFC 6238）二次验证，纯标准库实现（HMAC-SHA1）。

无第三方依赖：密钥生成、动态码计算、校验、恢复码均由 stdlib 完成。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time

_DIGITS = 6
_PERIOD = 30


def generate_secret() -> str:
    """返回 base32 编码的 160-bit 随机密钥（32 字符，无填充）。"""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii")


def _b32decode(secret: str) -> bytes:
    s = (secret or "").strip().upper().replace(" ", "")
    s += "=" * (-len(s) % 8)
    return base64.b32decode(s)


def provisioning_uri(secret: str, account: str, issuer: str = "inGrid") -> str:
    return (
        f"otpauth://totp/{issuer}:{account}"
        f"?secret={secret}&issuer={issuer}&algorithm=SHA1&digits={_DIGITS}&period={_PERIOD}"
    )


def current_code(secret: str, ts: int | None = None) -> str:
    ts = int(time.time() if ts is None else ts)
    counter = ts // _PERIOD
    msg = struct.pack(">Q", counter)
    digest = hmac.new(_b32decode(secret), msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** _DIGITS)
    return str(code).zfill(_DIGITS)


def verify(secret: str, code: str, window: int = 1, ts: int | None = None) -> bool:
    code = (code or "").strip()
    if len(code) != _DIGITS or not code.isdigit():
        return False
    now = int(time.time() if ts is None else ts)
    for offset in range(-window, window + 1):
        if hmac.compare_digest(current_code(secret, now + offset * _PERIOD), code):
            return True
    return False


def generate_recovery_codes(n: int = 10) -> list[str]:
    """返回明文恢复码（仅此一次展示）；存储时只存哈希。"""
    return [secrets.token_urlsafe(16) for _ in range(n)]


def hash_recovery_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()
