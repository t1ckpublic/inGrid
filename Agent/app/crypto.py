"""密钥加密存储。

用 Fernet（cryptography 库）对配置里的敏感字段（apiKey 等）做静态加密：
- 密钥来源：SECRET_KEY 环境变量（优先）；否则用数据目录下持久化的随机密钥文件（0600）。
- 密文带 `enc:` 前缀；无前缀的旧明文在读取时原样返回，保存时惰性迁移为密文。
- 解密失败（密钥变更）返回空串，不抛异常、不拖垮服务。
"""
from __future__ import annotations

import base64
import hashlib
import os

from .config import DATA_DIR

_PREFIX = "enc:"
_KEY_FILE = DATA_DIR / "secret.key"


def _derive_key(material: bytes) -> bytes:
    """把任意长度密钥材料派生为 32 字节 urlsafe base64（Fernet 要求的格式）。"""
    return base64.urlsafe_b64encode(hashlib.sha256(material).digest())


def _load_key() -> bytes:
    env = os.environ.get("SECRET_KEY", "").strip()
    if env:
        return _derive_key(env.encode("utf-8"))
    if _KEY_FILE.exists():
        material = _KEY_FILE.read_bytes()
        if material:
            return _derive_key(material)
    material = os.urandom(32)
    _KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    _KEY_FILE.write_bytes(material)
    try:
        os.chmod(_KEY_FILE, 0o600)
    except OSError:
        pass
    return _derive_key(material)


def _fernet():
    from cryptography.fernet import Fernet

    return Fernet(_load_key())


def encrypt_secret(value: str) -> str:
    if not value:
        return ""
    if value.startswith(_PREFIX):
        return value  # 已是密文
    return _PREFIX + _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(value: str) -> str:
    if not value:
        return ""
    if not value.startswith(_PREFIX):
        return value  # 旧明文（下次保存时迁移）
    try:
        return _fernet().decrypt(value[len(_PREFIX):].encode("ascii")).decode("utf-8")
    except Exception:
        return ""
