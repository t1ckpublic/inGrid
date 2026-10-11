"""图片提取与审查合并的回归测试（20261011 五平台修复轮）。"""
from __future__ import annotations

from app.pipeline import review, rules
from app.pipeline.fetch import extract_product


def test_merge_across_sources_collapses_same_term():
    """同一命中词跨标题/要点/描述/页面文本只保留一条，来源并入 sources。"""
    product = {
        "id": "P1",
        "data": {
            "name": "Apple Watch SE 3",
            "brand": "",
            "seller": "",
            "officialStore": False,
            "bullets": ["Brand：Apple"],
            "description": "Compatible with Apple Watch bands",
            "pageText": "Apple Watch SE 3 Brand：Apple Compatible with Apple Watch bands",
        },
        "ocr": [],
    }
    ids = iter(range(1, 999))
    findings = review.review_product(product, "eBay", {"llm": {}}, lambda: f"F{next(ids)}")
    apple = [f for f in findings if f["title"] == "敏感词命中：Apple"]
    assert len(apple) == 1
    assert set(apple[0]["sources"]) >= {"product_title", "bullets", "product_description", "page_text"}


def test_merge_keeps_distinct_terms():
    """不同词条/不同规则不合并。"""
    ids = iter(range(1, 999))
    findings = rules.scan_text("best seller, guaranteed quality", "product_title", lambda: f"F{next(ids)}")
    merged = rules.merge_across_sources(findings)
    assert len(merged) == len(findings) >= 2


def test_lazy_data_src_collected_over_placeholder():
    """懒加载图 src 是占位 gif 时，真图从 data-src 入集。"""
    html = """
    <html><body><main>
      <h1>测试商品</h1>
      <img src="https://detail.tmall.com/x_files/s.gif"
           data-src="https://img.alicdn.com/imgextra/i2/1/O1CN01R2UnNJ_!!1.jpg" class="descV8-singleImage-image">
    </main></body></html>
    """
    p = extract_product(html, "https://detail.tmall.com/item.htm?id=1")
    assert any("O1CN01R2UnNJ" in u for u in p["imageUrls"])
    assert not any(u.endswith("s.gif") for u in p["imageUrls"])


def test_thumbnail_upscaled_to_original():
    """各平台缩略图升级为原图：尺寸标记被改写/去除，同图折叠成一张。"""
    html = """
    <html><body><main>
      <h1>测试商品</h1>
      <img src="https://i.ebayimg.com/images/g/abc/s-l140.webp">
      <img src="https://i.ebayimg.com/images/g/abc/s-l1600.webp">
    </main></body></html>
    """
    p = extract_product(html, "https://www.ebay.com/itm/1")
    urls = p["imageUrls"]
    assert any("s-l1600" in u for u in urls)
    assert not any("s-l140" in u for u in urls)  # 小图已升级，不再以小尺寸留存
    assert len(urls) == 1  # 同图两个分辨率折叠成一张

    html_tb = """
    <html><body><main>
      <h1>测试商品</h1>
      <img src="https://img.alicdn.com/x.jpg_60x60q90.jpg">
      <img src="https://img.alicdn.com/x.jpg_800x800q90.jpg">
    </main></body></html>
    """
    p2 = extract_product(html_tb, "https://item.taobao.com/item.htm?id=1")
    urls2 = p2["imageUrls"]
    assert any(u.endswith("/x.jpg") for u in urls2)  # 去尺寸后缀得原图
    assert not any("_60x60" in u or "_800x800" in u for u in urls2)
    assert len(urls2) == 1


def test_comment_images_excluded():
    """评论区容器内的图片不进商品图集，商品图不受影响。"""
    html = """
    <html><body><main>
      <h1>测试商品</h1>
      <img src="https://img.alicdn.com/main.jpg_800x800q90.jpg">
      <div class="comments--abc123">
        <img src="https://img.alicdn.com/buyer-show.jpg_400x400.jpg">
      </div>
    </main></body></html>
    """
    p = extract_product(html, "https://item.taobao.com/item.htm?id=1")
    urls = p["imageUrls"]
    assert any("main.jpg" in u for u in urls)
    assert not any("buyer-show" in u for u in urls)
