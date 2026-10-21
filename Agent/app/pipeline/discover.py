"""搜索发现：按平台真实搜索页结构解析商品链接 → DuckDuckGo 回退 → （调用方）demo 目录。"""
from __future__ import annotations

from urllib.parse import quote_plus

from ..config import HTTP_TIMEOUT
from . import fetch

# 各平台搜索页 URL 模板 + 商品链接特征（来自平台真实搜索页结构）
_PLATFORM_SEARCH = {
    "Amazon": ("https://www.amazon.com/s?k={q}", ["/dp/", "/gp/product/"]),
    "eBay": ("https://www.ebay.com/sch/i.html?_nkw={q}", ["/itm/"]),
    "Walmart": ("https://www.walmart.com/search?q={q}", ["/ip/"]),
    "Shopee": ("https://shopee.com/search?keyword={q}", ["-i."]),
    "Lazada": ("https://www.lazada.com/catalog/?q={q}", ["-i", "/products/"]),
    "Temu": ("https://www.temu.com/search_result.html?search_key={q}", ["/g-", "-g-"]),
    "AliExpress": ("https://www.aliexpress.com/w/wholesale-{q}.html", ["/item/"]),
    "Etsy": ("https://www.etsy.com/search?q={q}", ["/listing/"]),
    "Rakuten": ("https://search.rakuten.co.jp/search/mall/{q}/", ["item.rakuten.co.jp"]),
    "Mercari": ("https://jp.mercari.com/search?keyword={q}", ["/item/"]),
    "Coupang": ("https://www.coupang.com/np/search?q={q}", ["/vp/products/"]),
    "Flipkart": ("https://www.flipkart.com/search?q={q}", ["/p/"]),
    "Allegro": ("https://allegro.pl/listing?string={q}", ["/oferta/", "/produkt/"]),
    "MercadoLibre": ("https://listado.mercadolibre.com.mx/{q}", ["/ML", "/p/"]),
    "OTTO": ("https://www.otto.de/suche/{q}/", ["/p/"]),
    "Zalando": ("https://www.zalando.co.uk/catalog/?q={q}", [".html"]),
    "Ozon": ("https://www.ozon.ru/search/?text={q}", ["/product/"]),
    "Wildberries": ("https://www.wildberries.ru/catalog/0/search.aspx?search={q}", ["/catalog/", "detail.aspx"]),
    "Shopify": ("https://shopify.com/search?q={q}", ["/products/"]),
    "Taobao": ("https://s.taobao.com/search?q={q}", ["item.htm"]),
    "Tmall": ("https://list.tmall.com/search_product.htm?q={q}", ["detail.tmall.com", "item.htm"]),
    "JD": ("https://search.jd.com/Search?keyword={q}", ["item.jd.com"]),
}

_DDGS_PREFER = ("/dp/", "/gp/product", "/itm/", "/ip/", "/item/", "/listing/", "/product", "/p/", "-i.", "/pd/",
                "item.rakuten.co.jp", "/vp/products/", "item.jd.com", "item.htm", "/oferta/", "/products/",
                "detail.aspx")


def discover_via_platform_search(platform: str, keyword: str, limit: int = 8) -> list[dict]:
    """直接抓平台搜索页并解析商品链接。页面不可达/无结果时抛异常由调用方降级。"""
    entry = _PLATFORM_SEARCH.get(platform)
    if not entry:
        raise RuntimeError(f"no search profile for {platform}")
    url_tpl, patterns = entry
    html = fetch.fetch_page(url_tpl.format(q=quote_plus(keyword)), timeout=HTTP_TIMEOUT)
    links = fetch.extract_product_links(html, url_tpl.format(q=quote_plus(keyword)), patterns, limit=limit)
    if not links:
        raise RuntimeError("platform search returned no product links")
    return links


def discover_via_ddg(platform: str, keyword: str, limit: int = 8) -> list[dict]:
    """DuckDuckGo 站内搜索商品页（依赖 ddgs 包）。失败抛异常由调用方降级。"""
    from ddgs import DDGS  # 延迟导入：可选依赖

    from ..config import PLATFORM_DOMAINS

    domain = PLATFORM_DOMAINS.get(platform, "amazon.com")
    with DDGS() as ddgs:
        results = list(ddgs.text(f"site:{domain} {keyword}", max_results=limit * 2))
    out = []
    for r in results:
        url = r.get("href") or ""
        title = (r.get("title") or url)[:160]
        if url.startswith("http"):
            out.append({"url": url, "name": title})
    # 优先商品详情页，搜索结果页靠后
    out.sort(key=lambda h: 0 if any(pat in h["url"] for pat in _DDGS_PREFER) else 1)
    out = out[:limit]
    if not out:
        raise RuntimeError("ddg returned no results")
    return out


def discover(platform: str, keyword: str, limit: int = 8) -> tuple[list[dict], str]:
    """按链式策略发现商品：平台搜索页 → DDG。返回 (links, channel)。"""
    errors = []
    try:
        return discover_via_platform_search(platform, keyword, limit), "platform-search"
    except Exception as exc:  # noqa: BLE001
        errors.append(f"platform-search: {type(exc).__name__}")
    try:
        return discover_via_ddg(platform, keyword, limit), "ddg"
    except Exception as exc:  # noqa: BLE001
        errors.append(f"ddg: {type(exc).__name__}")
    raise RuntimeError("; ".join(errors))
