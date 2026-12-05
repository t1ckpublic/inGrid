"""密钥加密存储 + TOTP 二次验证的单元测试。"""
import base64

from app import crypto, totp


def test_crypto_roundtrip():
    secret = "sk-not-a-real-key-1234"
    enc = crypto.encrypt_secret(secret)
    assert enc.startswith("enc:")
    assert enc != secret
    assert crypto.decrypt_secret(enc) == secret
    # 已加密值幂等（不重复加密）
    assert crypto.encrypt_secret(enc) == enc
    # 空值与旧明文原样返回（惰性迁移兼容）
    assert crypto.decrypt_secret("") == ""
    assert crypto.decrypt_secret("legacy-plaintext") == "legacy-plaintext"


def test_totp_known_vector():
    """RFC 6238 附录 B 测试向量：secret = ASCII '12345678901234567890'，T=59s → 6 位码 287082。"""
    secret = base64.b32encode(b"12345678901234567890").decode("ascii")
    assert totp.current_code(secret, ts=59) == "287082"
    assert totp.verify(secret, "287082", ts=59)
    # 相邻时间窗也能通过（窗口 ±1）
    assert totp.verify(secret, "287082", ts=89, window=1)
    # 错误码 / 错误格式应失败
    assert not totp.verify(secret, "000000", ts=59)
    assert not totp.verify(secret, "abc", ts=59)


def test_totp_generate_and_recovery():
    secret = totp.generate_secret()
    assert len(secret) == 32
    code = totp.current_code(secret)
    assert len(code) == 6 and code.isdigit()
    assert totp.verify(secret, code)

    codes = totp.generate_recovery_codes(10)
    assert len(codes) == 10 and len(set(codes)) == 10
    # 恢复码只存哈希，不存明文
    hashes = [totp.hash_recovery_code(c) for c in codes]
    assert totp.hash_recovery_code(codes[0]) in hashes
    assert codes[0] not in hashes
