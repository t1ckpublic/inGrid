"""页面抓取与商品信息抽取（纯 stdlib 解析，无 bs4 依赖）。

按平台（Amazon / eBay / Shopee / Lazada / Walmart / Temu / Shopify）适配真实页面结构：
- 平台专属的标题 / 价格 / 五点 / 描述 / 品牌 / 图片选择器
- page_text 限定在商品内容区域，并过滤网页模板（导航/客服/页脚）噪声，
  避免把平台 chrome 文案误当商品内容送审
- 商品图 URL 预过滤（图标/精灵图/占位图不进下载与 OCR）
"""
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


# ---------------------------------------------------------------- 平台结构画像
# 每个平台给出真实页面中各字段的 id / class 定位；未命中的平台走通用回退（JSON-LD / og / h1 / li）。

PLATFORM_PROFILES: list[dict[str, Any]] = [
    {
        "name": "amazon",
        "hosts": ["amazon."],
        "title_ids": ["productTitle"],
        "price_ids": ["priceblock_ourprice", "price_inside_buybox", "corePrice_feature_div", "corePriceDisplay_desktop_feature_div"],
        "price_classes": ["a-offscreen"],
        "bullet_region_ids": ["feature-bullets"],
        "desc_ids": ["productDescription", "aplus", "aplus_feature_div"],
        "brand_ids": ["bylineInfo"],
        "image_attrs": ["data-a-dynamic-image"],
        "image_ids": ["landingImage", "imgBlkFront", "img-canvas"],
        "content_ids": ["dp", "ppd", "dp-container"],
        "link_patterns": ["/dp/", "/gp/product/"],
    },
    {
        "name": "ebay",
        "hosts": ["ebay."],
        "title_classes": ["x-item-title__mainTitle", "it-ttl"],
        "price_classes": ["x-price-primary", "prcIsum", "mm-saleDscPrc"],
        "bullet_region_classes": ["ux-layout-section-evo__col"],
        "desc_ids": ["viTabs_0_is", "desc_div"],
        "brand_classes": ["x-item-title__brand"],
        "image_classes": ["ux-image-carousel-item", "vi-image-gallery"],
        "content_ids": ["CenterPanelInternal", "mainContent"],
        "link_patterns": ["/itm/"],
    },
    {
        "name": "walmart",
        "hosts": ["walmart."],
        "title_ids": ["main-title"],
        "price_classes": ["price-characteristic"],
        "desc_ids": ["product-description"],
        "brand_classes": ["prod-brandName"],
        "content_ids": ["maincontent"],
        "link_patterns": ["/ip/"],
    },
    {
        "name": "shopee",
        "hosts": ["shopee."],
        "title_classes": ["product-title"],
        "price_classes": ["price"],
        "content_ids": ["main"],
        "link_patterns": ["-i."],
    },
    {
        "name": "lazada",
        "hosts": ["lazada."],
        "title_classes": ["pdp-product-title"],
        "price_classes": ["pdp-price"],
        "desc_classes": ["pdp-product-description"],
        "content_ids": ["pdp"],
        "link_patterns": ["-i", "/products/"],
    },
    {
        "name": "temu",
        "hosts": ["temu."],
        "title_classes": ["goods-title"],
        "content_ids": ["app"],
        "link_patterns": ["/g-", "-g-"],
    },
    {
        "name": "shopify",
        "hosts": ["myshopify."],
        "title_classes": ["product-single__title", "product__title"],
        "price_classes": ["product__price", "price-item"],
        "desc_classes": ["product-single__description", "product__description"],
        "content_ids": ["MainContent", "main"],
        "link_patterns": ["/products/"],
    },
]

# 网页模板（chrome）噪声：整句命中才剔除，避免误伤商品正文中的合规风险词
_CHROME_PHRASES = [
    "免费的产品支持", "实时电话/聊天", "制造商联系信息", "分步故障排除指南", "帮助视频",
    "加入购物车", "立即购买", "我的账户", "网站导航", "亚马逊联盟伙伴",
    "Amazon Export Sales", "free product support", "live phone/chat",
    "customer service", "add to cart", "buy now", "sign in", "create account",
]

# 图片 URL 噪声：图标 / 精灵图 / 占位图不进下载与 OCR
_IMAGE_DENY = re.compile(
    r"(icon|sprite|pixel|spacer|transparent|loading|arrow|blank|placeholder|grey-pixel|nav-|,SS\d|_AC_US\d{2,}_|_SX\d{1,2}_)",
    re.I,
)

_BOILER_SENT = [p.lower() for p in _CHROME_PHRASES]


def _profile_for(url: str) -> dict | None:
    host = (urlparse(url).hostname or "").lower()
    for profile in PLATFORM_PROFILES:
        if any(h in host for h in profile["hosts"]):
            return profile
    return None


def _filter_chrome(text: str) -> str:
    """剔除网页模板噪声句（整句包含 chrome 短语才删）。"""
    if not text:
        return ""
    sentences = re.split(r"(?<=[。.!?？！])\s+|\n+", text)
    kept = [s for s in sentences if not any(p in s.lower() for p in _BOILER_SENT)]
    return " ".join(kept)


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
    if _IMAGE_DENY.search(url):
        return None
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
            resp = client.get(url)
        if resp.status_code < 400 and len(resp.content) > 2048:  # 小于 2KB 多为图标/占位图
            return resp.content
    except httpx.HTTPError:
        return None
    return None


class _ProductParser(HTMLParser):
    """商品页解析器：通用回退（title/meta/JSON-LD/h1/li）+ 平台画像桶（title/price/bullets/desc/brand/page）。"""

    def __init__(self, base_url: str, profile: dict | None):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.profile = profile or {}
        # 通用回退
        self.title = ""
        self.meta: dict[str, str] = {}
        self.json_ld: list[dict] = []
        self.h1: list[str] = []
        self.list_items: list[str] = []
        self.images: list[str] = []
        self.text_parts: list[str] = []
        # 平台桶
        self.buckets: dict[str, list[str]] = {"title": [], "price": [], "bullets": [], "desc": [], "brand": [], "page": []}
        self._stack: list[tuple[str, str, str, bool]] = []  # (tag, id, classes, opened_content_region)
        self._capture: str | None = None
        self._buf: list[str] = []
        self._json_buf: list[str] | None = None
        self._content_depth = 0
        self.seen_content_region = False

    # ---------------- 匹配辅助 ----------------

    def _any_stack(self, ids_key: str = "", classes_key: str = "") -> bool:
        ids = set(self.profile.get(ids_key, [])) if ids_key else set()
        classes = set(self.profile.get(classes_key, [])) if classes_key else set()
        for _tag, eid, ecls, _ in self._stack:
            if eid and eid in ids:
                return True
            if ecls and any(c in ecls.split() for c in classes):
                return True
        return False

    def _in_region(self, ids_key: str = "", classes_key: str = "") -> bool:
        return self._any_stack(ids_key, classes_key)

    # ---------------- 标签事件 ----------------

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        attr = {k.lower(): (v or "") for k, v in attrs}
        eid = attr.get("id", "")
        ecls = attr.get("class", "")
        opened = False
        content_ids = set(self.profile.get("content_ids", []))
        if eid and eid in content_ids:
            opened = True
            self._content_depth += 1
            self.seen_content_region = True
        self._stack.append((tag, eid, ecls, opened))

        if tag == "meta":
            key = (attr.get("property") or attr.get("name") or "").lower()
            if key and attr.get("content"):
                self.meta[key] = attr["content"]
        elif tag == "script" and attr.get("type", "").lower() == "application/ld+json":
            self._json_buf = []
        elif tag in ("h1", "title", "li"):
            self._capture = tag
            self._buf = []
        elif tag == "img":
            self._handle_img(attr)

    def _handle_img(self, attr: dict[str, str]):
        # 平台动态图 JSON（Amazon data-a-dynamic-image: {"https://...": [w,h], ...}）
        for dyn_attr in self.profile.get("image_attrs", []):
            raw = attr.get(dyn_attr)
            if raw:
                try:
                    data = json.loads(raw)
                    for u in sorted(data.keys(), key=lambda k: -(data[k][0] * data[k][1] if isinstance(data[k], list) else 0)):
                        self._push_image(u)
                except (json.JSONDecodeError, TypeError, IndexError):
                    pass
        src = attr.get("src") or attr.get("data-src") or ""
        if src:
            self._push_image(urljoin(self.base_url, src))

    def _push_image(self, url: str):
        if url.startswith("data:") or _IMAGE_DENY.search(url):
            return
        if re.search(r"\.(png|jpe?g|webp)(\?|$)", url, re.I) and url not in self.images:
            self.images.append(url)

    def handle_endtag(self, tag: str):
        if self._stack:
            _tag, _id, _cls, opened = self._stack.pop()
            if opened:
                self._content_depth = max(0, self._content_depth - 1)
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
        text = re.sub(r"\s+", " ", data).strip()
        if len(text) < 2:
            return
        # 平台桶：按画像归类页面文字
        if self._in_region("bullet_region_ids", "bullet_region_classes") and 6 <= len(text) <= 300:
            self.buckets["bullets"].append(text)
        elif self._any_stack("price_ids", "price_classes") and re.search(r"[$€£¥\d]", text):
            self.buckets["price"].append(text)
        elif self._any_stack("desc_ids", "desc_classes") and len(text) >= 20:
            self.buckets["desc"].append(text)
        elif self._any_stack("brand_ids", "brand_classes") and len(text) <= 120:
            self.buckets["brand"].append(text)
        elif self._any_stack("title_ids", "title_classes") and len(text) >= 4:
            self.buckets["title"].append(text)
        # page_text：限定商品内容区域（有画像且区域出现过）；否则通用回退
        if self.seen_content_region:
            if self._content_depth > 0 and len(text) >= 20:
                self.buckets["page"].append(text)
        elif self._stack and self._stack[-1][0] in ("p", "span", "div", "td") and len(text) >= 20:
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


def _dedup_keep_order(items: list[str]) -> list[str]:
    seen = set()
    out = []
    for item in items:
        key = item.strip()
        if key and key not in seen:
            seen.add(key)
            out.append(key)
    return out


def _parse_brand(raw: str) -> str:
    """从 byline 文本提取品牌名：'Visit the Samsung Store' / 'Brand: Nike' / '品牌：华为'。"""
    m = re.search(r"(?:visit the|brand\s*[:：]|品牌\s*[:：])\s*([\w\s&.'\-]+?)(?:\s+store|\s*旗舰店|\s*$)", raw.strip(), re.I)
    if m:
        return m.group(1).strip()
    return raw.strip()[:60]


def extract_product(html: str, url: str) -> dict[str, Any]:
    """从 HTML 抽取商品信息：平台画像优先，JSON-LD/OG 补充，通用解析兜底。"""
    profile = _profile_for(url)
    parser = _ProductParser(url, profile)
    parser.feed(html[:800_000])
    b = parser.buckets

    node = _first_product_node(parser.json_ld) or {}
    offers = node.get("offers") if isinstance(node.get("offers"), dict) else {}

    # 价格：平台桶 > JSON-LD > og meta
    price = ""
    if b["price"]:
        m = re.search(r"([$€£¥]\s?[\d,]+(?:\.\d{1,2})?)", " ".join(b["price"]))
        price = m.group(1) if m else b["price"][0]
    if not price:
        price = str(offers.get("price") or parser.meta.get("og:price:amount") or "")
        currency = offers.get("priceCurrency") or parser.meta.get("og:price:currency") or ""
        if price and currency == "USD":
            price = f"${price}"
        elif price and currency:
            price = f"{currency} {price}"

    name = (
        (b["title"][0] if b["title"] else "")
        or node.get("name")
        or parser.meta.get("og:title")
        or (parser.h1[0] if parser.h1 else "")
        or parser.title
        or "Unknown product"
    )
    brand = ""
    if b["brand"]:
        brand = _parse_brand(" ".join(b["brand"]))
    if not brand:
        brand = node.get("brand", {}).get("name") if isinstance(node.get("brand"), dict) else (node.get("brand") or "")

    description = " ".join(b["desc"]) if b["desc"] else (node.get("description") or parser.meta.get("og:description") or "")
    bullets = _dedup_keep_order(b["bullets"] or parser.list_items)[:8]

    image = node.get("image")
    if isinstance(image, str):
        parser._push_image(image)
    elif isinstance(image, list):
        for img in reversed(image[:3]):
            if isinstance(img, str):
                parser._push_image(img)

    page_source = b["page"] if parser.seen_content_region else parser.text_parts
    page_text = _filter_chrome(" ".join(_dedup_keep_order(page_source)))[:3000]

    return {
        "brand": str(brand or ""),
        "name": re.sub(r"\s+", " ", str(name)).strip()[:200],
        "sku": str(node.get("sku") or node.get("mpn") or ""),
        "price": str(price or ""),
        "bullets": bullets,
        "description": re.sub(r"\s+", " ", str(description)).strip()[:2000],
        "specs": [],
        "images": len(parser.images),
        "pageText": page_text,
        "imageUrls": parser.images[:4],
        "platformProfile": (profile or {}).get("name", "generic"),
    }


def extract_product_links(html: str, base_url: str, patterns: list[str], limit: int = 10) -> list[dict]:
    """从平台搜索页提取商品详情页链接（平台搜索页结构解析）。"""

    class _LinkParser(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.links: list[str] = []

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
            if tag != "a":
                return
            href = next((v for k, v in attrs if k.lower() == "href" and v), "")
            if href:
                self.links.append(urljoin(base_url, href))

    parser = _LinkParser()
    parser.feed(html[:600_000])
    seen = set()
    out = []
    for link in parser.links:
        clean = link.split("#")[0]
        if clean in seen or not any(p in clean for p in patterns):
            continue
        seen.add(clean)
        out.append({"url": clean, "name": clean})
        if len(out) >= limit:
            break
    return out
