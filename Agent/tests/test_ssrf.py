"""SSRF 防护测试（Improvement.md 1.5 / 8.3）。

全部 DNS 与 HTTP 都走 mock，不触网。
"""
from __future__ import annotations

import socket

import pytest

from app.pipeline import fetch, ssrf


@pytest.fixture
def no_private(monkeypatch):
    """确保测试不受 SSRF_ALLOW_PRIVATE 环境影响。"""
    monkeypatch.setattr(ssrf, "_ALLOW_PRIVATE", False)


def fake_dns(mapping):
    def _getaddrinfo(host, port, proto=0):
        if host not in mapping:
            raise socket.gaierror(f"unknown host {host}")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0)) for ip in mapping[host]]
    return _getaddrinfo


def test_scheme_whitelist(no_private):
    for url in ("file:///etc/passwd", "ftp://example.com/x", "gopher://x", "javascript:alert(1)"):
        with pytest.raises(ssrf.SSRFError):
            ssrf.validate_outbound_url(url)


def test_blocks_loopback_private_linklocal(no_private, monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", fake_dns({
        "localhost": ["127.0.0.1"],
        "internal.lan": ["10.0.0.8"],
        "metadata.aws": ["169.254.169.254"],
        "v6local": ["::1"],
        "one-public-one-private": ["93.184.216.34", "192.168.1.1"],
    }))
    for host in ("localhost", "internal.lan", "metadata.aws", "v6local"):
        with pytest.raises(ssrf.SSRFError):
            ssrf.validate_outbound_url(f"http://{host}/")
    # 任一解析 IP 为私网即拒绝（防 DNS 轮询绕过）
    with pytest.raises(ssrf.SSRFError):
        ssrf.validate_outbound_url("http://one-public-one-private/")


def test_blocks_decimal_and_mapped_ip_literals(no_private):
    # 回环/私网的字面量形式（不经 DNS）
    for url in ("http://127.0.0.1/", "http://2130706433/", "http://0x7f000001/",
                "http://[::1]/", "http://10.1.2.3/", "http://169.254.169.254/latest/meta-data"):
        with pytest.raises(ssrf.SSRFError):
            ssrf.validate_outbound_url(url)


def test_rejects_credentials_in_url(no_private, monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", fake_dns({"example.com": ["93.184.216.34"]}))
    with pytest.raises(ssrf.SSRFError):
        ssrf.validate_outbound_url("http://user:pass@example.com/")


def test_dns_failure_blocked(no_private, monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", fake_dns({}))
    with pytest.raises(ssrf.SSRFError):
        ssrf.validate_outbound_url("http://nonexistent.example/")


def test_redirect_to_private_blocked(no_private, monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", fake_dns({
        "example.com": ["93.184.216.34"],
        "evil.internal": ["192.168.0.1"],
    }))

    class Resp:
        def __init__(self, status, location=""):
            self.status_code = status
            self.is_redirect = status in (301, 302, 303, 307, 308)
            self.headers = {"location": location} if location else {}

        def iter_bytes(self, n):
            yield b"ok"

    class Client:
        def __init__(self, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url):
            if "example.com" in url:
                return Resp(302, "http://evil.internal/admin")
            raise AssertionError("redirect target must never be fetched")

    monkeypatch.setattr(ssrf.httpx, "Client", Client)
    with pytest.raises(ssrf.SSRFError):
        ssrf.fetch_text_checked("http://example.com/start")


def test_fetch_page_wraps_ssrf_error(no_private, monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", fake_dns({"localhost": ["127.0.0.1"]}))
    with pytest.raises(fetch.FetchError):
        fetch.fetch_page("http://localhost:8000/internal")


def test_too_many_redirects(no_private, monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", fake_dns({"example.com": ["93.184.216.34"]}))

    class Resp:
        status_code = 302
        is_redirect = True
        headers = {"location": "http://example.com/next"}

    class Client:
        def __init__(self, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url):
            return Resp()

    monkeypatch.setattr(ssrf.httpx, "Client", Client)
    with pytest.raises(ssrf.SSRFError):
        ssrf.fetch_text_checked("http://example.com/loop")
