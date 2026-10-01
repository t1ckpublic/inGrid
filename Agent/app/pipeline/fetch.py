"""页面抓取与商品信息抽取（纯 stdlib 解析，无 bs4 依赖）。"""
from __future__ import annotations

import json
import re
from html import unescape
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from ..config import HTTP_TIMEOUT, USER_AGENT


class FetchError(Exception):
    pass


def validate_url(url: str) -> str:
    """校验并规范化 URL；不合法抛 FetchError。允许无点主机名（localhost / Docker 服务名）。"""
    url = (url or "").strip()
    if not url:
        raise FetchError("Empty URL")
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    parsed = urlparse(url)
    host = parsed.hostname or ""
    if not host or not re.match(r"^[a-z0-9][a-z0-9.\-]*$", host, re.I):
        raise FetchError(f"Invalid URL: {url}")
    return url


def fetch_page(url: str, timeout: float = HTTP_TIMEOUT) -> str:
    """抓取页面 HTML。"""
    try:
        with httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8"},
        ) as client:
            resp = client.get(url)
    except httpx.HTTPError as exc:
        raise FetchError(f"{type(exc).__name__}: {exc}") from exc
    if resp.status_code >= 400:
        raise FetchError(f"HTTP {resp.status_code}")
    return resp.text


def download_image(url: str, timeout: float = HTTP_TIMEOUT) -> bytes | None:
    """下载图片字节；失败返回 None（单图失败不中断流水线）。"""
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
            resp = client.get(url)
        if resp.status_code < 400 and len(resp.content) > 512:
            return resp.content
    except httpx.HTTPError:
        return None
    return None


class _ProductParser(HTMLParser):
    """轻量商品页解析器：title / meta / JSON-LD / h1 / 列表 / 图片。"""

    def __init__(self, base_url: str):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.title = ""
        self.meta: dict[str, str] = {}
        self.json_ld: list[dict] = []
        self.h1: list[str] = []
        self.list_items: list[str] = []
        self.images: list[str] = []
        self.text_parts: list[str] = []
        self._tag_stack: list[str] = []
        self._capture: str | None = None
        self._buf: list[str] = []
        self._json_buf: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        attr = {k.lower(): (v or "") for k, v in attrs}
        self._tag_stack.append(tag)
        if tag == "meta":
            key = (attr.get("property") or attr.get("name") or "").lower()
            if key and attr.get("content"):
                self.meta[key] = attr["content"]
        elif tag == "script" and attr.get("type", "").lower() == "application/ld+json":
            self._json_buf = []
        elif tag in ("h1", "title", "li"):
            self._capture = tag
            self._buf = []
        elif tag == "img" and attr.get("src"):
            src = attr["src"]
            if src.startswith("data:"):
                return
            full = urljoin(self.base_url, src)
            if re.search(r"\.(png|jpe?g|webp)(\?|$)", full, re.I) and full not in self.images:
                self.images.append(full)

    def handle_endtag(self, tag: str):
        if self._tag_stack and self._tag_stack[-1] == tag:
            self._tag_stack.pop()
        if tag == "script" and self._json_buf is not None:
            raw = "".join(self._json_buf).strip()
            self._json_buf = None
            try:
                data = json.loads(raw)
                items = data if isinstance(data, list) else [data]
                for item in items:
                    if isinstance(item, dict):
                        self.json_ld.append(item)
            except json.JSONDecodeError:
                pass
        elif self._capture == tag:
            text = unescape("".join(self._buf)).strip()
            text = re.sub(r"\s+", " ", text)
            if text:
                if tag == "title":
                    self.title = text
                elif tag == "h1":
                    self.h1.append(text)
                elif tag == "li" and 6 <= len(text) <= 300:
                    self.list_items.append(text)
            self._capture = None
            self._buf = []

    def handle_data(self, data: str):
        if self._json_buf is not None:
            self._json_buf.append(data)
            return
        if self._capture:
            self._buf.append(data)
        elif self._tag_stack and self._tag_stack[-1] in ("p", "span", "div", "td"):
            text = data.strip()
            if len(text) >= 20:
                self.text_parts.append(text)


def _first_product_node(json_ld: list[dict]) -> dict | None:
    for node in json_ld:
        t = node.get("@type")
        types = t if isinstance(t, list) else [t]
        if any(str(x).lower() == "product" for x in types):
            return node
        graph = node.get("@graph")
        if isinstance(graph, list):
            found = _first_product_node([g for g in graph if isinstance(g, dict)])
            if found:
                return found
    return None


def extract_product(html: str, url: str) -> dict[str, Any]:
    """从 HTML 抽取商品信息，产出 UI 需要的 product.data 结构。"""
    parser = _ProductParser(url)
    parser.feed(html[:800_000])

    node = _first_product_node(parser.json_ld) or {}
    offers = node.get("offers") if isinstance(node.get("offers"), dict) else {}
    price = offers.get("price") or parser.meta.get("og:price:amount") or ""
    currency = offers.get("priceCurrency") or parser.meta.get("og:price:currency") or ""
    if price and currency == "USD":
        price = f"${price}"
    elif price and currency:
        price = f"{currency} {price}"

    name = (
        node.get("name")
        or parser.meta.get("og:title")
        or (parser.h1[0] if parser.h1 else "")
        or parser.title
        or "Unknown product"
    )
    brand = node.get("brand", {}).get("name") if isinstance(node.get("brand"), dict) else (node.get("brand") or "")
    description = node.get("description") or parser.meta.get("og:description") or ""
    image = node.get("image")
    if isinstance(image, str) and image not in parser.images:
        parser.images.insert(0, image)
    elif isinstance(image, list):
        for img in reversed(image[:3]):
            if isinstance(img, str) and img not in parser.images:
                parser.images.insert(0, img)

    bullets = [b for b in parser.list_items[:8]]
    page_text = " ".join(parser.text_parts)[:3000]

    return {
        "brand": str(brand or ""),
        "name": str(name).strip()[:200],
        "sku": str(node.get("sku") or node.get("mpn") or ""),
        "price": str(price or ""),
        "bullets": bullets,
        "description": re.sub(r"\s+", " ", str(description)).strip()[:2000],
        "specs": [],
        "images": len(parser.images),
        "pageText": page_text,
        "imageUrls": parser.images[:4],
    }
