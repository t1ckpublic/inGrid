"""图片提取与审查合并的回归测试（20261011 五平台修复轮 + 20261020 国内三平台轮）。"""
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


def test_taobao_detail_images_ranked_before_decoration():
    """淘宝/天猫：图文详情（descV8）图排在页面装饰图之前，即使装饰图 DOM 更靠前。"""
    html = """
    <html><body><main>
      <h1>测试商品</h1>
      <div class="some-decoration"><img src="https://img.alicdn.com/logo-noise.jpg_800x800q90.jpg"></div>
      <div class="other-decor"><img src="https://img.alicdn.com/banner-noise.jpg_1500x256q90.jpg"></div>
      <div class="descV8-singleImage"><img src="https://img.alicdn.com/detail-real.jpg_1200x1200q90.jpg"></div>
    </main></body></html>
    """
    p = extract_product(html, "https://item.taobao.com/item.htm?id=1")
    urls = p["imageUrls"]
    assert "detail-real" in " ".join(urls)  # 图文详情图被拾取
    assert urls.index([u for u in urls if "detail-real" in u][0]) < \
        urls.index([u for u in urls if "logo-noise" in u][0])  # 详情图排在装饰图之前


def test_jd_gallery_and_detail_kept_recommendation_excluded():
    """京东：画廊缩略图 / 主图 / 图文详情图保留，最近感兴趣推荐位图剔除。"""
    html = """
    <html><body><main>
      <h1>测试商品</h1>
      <div class="image-carousel-track vertical">\
<div class="item"><img class="image" src="https://img.jd.com/gallery1.jpg"></div></div>
      <div class="stage" id="spec-n1"><img class="zoom-img" id="spec-img" src="https://img.jd.com/main.jpg"></div>
      <div class="recommend continuous-product"><img src="https://img.jd.com/rec-noise.jpg"></div>
      <div id="detail-main"><img class="shop-editor-floor" src="https://img.jd.com/detail1.jpg"></div>
    </main></body></html>
    """
    p = extract_product(html, "https://item.jd.com/1.html")
    urls = p["imageUrls"]
    assert any("gallery1" in u for u in urls)   # 画廊商品图
    assert any("main.jpg" in u for u in urls)   # 主图 stage
    assert any("detail1" in u for u in urls)    # 图文详情
    assert not any("rec-noise" in u for u in urls)  # 推荐位非商品图


def test_alibaba_user_content_images_excluded():
    """阿里系用户内容图（问大家头像 / 默认头像 / 评价图）按 URL 特征剔除。"""
    html = """
    <html><body><main>
      <h1>测试商品</h1>
      <img src="https://img.alicdn.com/avatar.jpg_!!1-0-userheaderimgshow.jpg">
      <img src="https://img.alicdn.com/def.jpg_!!0-mytaobao.jpg">
      <img src="https://img.alicdn.com/rate.jpg_!!1-0-rate.jpg">
      <img src="https://img.alicdn.com/real.jpg_800x800q90.jpg">
    </main></body></html>
    """
    p = extract_product(html, "https://item.taobao.com/item.htm?id=1")
    urls = p["imageUrls"]
    assert any("real.jpg" in u for u in urls)
    assert not any(k in u for u in urls for k in ("userheaderimgshow", "0-mytaobao", "-0-rate"))


def test_jd_cdn_size_normalized_and_lazyload_collected():
    """京东：/nX/ 缩略段升为 n0 原图、sWxH_jfs 缩放前缀去除；图文详情 data-lazyload 真图入集。"""
    html = """
    <html><body><main>
      <h1>测试商品</h1>
      <div class="image-carousel-track vertical">\
<div class="item"><img class="image" src="//img10.360buyimg.com/n1/s50x50_jfs/t1/aaa/1.jpg"></div></div>
      <div class="stage" id="spec-n1"><img class="zoom-img" id="spec-img" \
src="//img10.360buyimg.com/n0/jfs/t1/bbb/2.jpg!q70.dpg"></div>
      <div id="detail-main"><img class="shop-editor-floor" \
data-lazyload="//img13.360buyimg.com/imgzone/jfs/t1/ccc/3.jpg"></div>
    </main></body></html>
    """
    p = extract_product(html, "https://item.jd.com/1.html")
    urls = p["imageUrls"]
    assert any("img10.360buyimg.com/n0/jfs/t1/aaa/1.jpg" in u for u in urls)  # 缩略图升为 n0 原图
    assert not any("s50x50" in u for u in urls)     # 缩放前缀已去除
    assert not any("!q70" in u for u in urls)       # 降质后缀已去除
    assert any("imgzone/jfs/t1/ccc/3.jpg" in u for u in urls)  # 懒加载图文详情图


def test_1688_gallery_background_and_detail_images():
    """1688：图库缩略图在 style 背景图里（.jpg_b.jpg / .jpg_.webp 变体归一化），
    图文详情图采集，店铺推荐位剔除。"""
    html = """
    <html><body>
      <div id="productTitle"><div class="module-od-title"><div class="title-content"><h1>铁皮棘轮套装</h1></div></div></div>
      <div id="gallery" class="module-od-picture-gallery">
        <div class="pic-list-for-plugin">
          <span style="background-image: url(&quot;https://cbu01.alicdn.com/img/ibank/O1CN01abc_!!1-0-cib.jpg_b.jpg&quot;);"></span>
        </div>
        <div class="od-gallery-preview"><img class="preview-img" \
src="https://cbu01.alicdn.com/img/ibank/O1CN01abc_!!1-0-cib.jpg_.webp"></div>
      </div>
      <div id="description" class="module-od-product-description"><div class="html-description">\
<img src="https://cbu01.alicdn.com/img/ibank/3804351040_1080661166.jpg"></div></div>
      <div class="module-od-shop-product-recommend"><img class="offer-img" \
src="https://cbu01.alicdn.com/img/ibank/rec-noise.jpg"></div>
    </body></html>
    """
    p = extract_product(html, "https://detail.1688.com/offer/1.html")
    urls = p["imageUrls"]
    assert any(u.endswith("O1CN01abc_!!1-0-cib.jpg") for u in urls)  # 背景图 + src 变体归一化到原图
    assert not any("_b.jpg" in u or "_.webp" in u for u in urls)
    assert sum(1 for u in urls if "O1CN01abc" in u) == 1  # 同图多来源折叠成一张
    assert any("3804351040" in u for u in urls)  # 图文详情图
    assert not any("rec-noise" in u for u in urls)  # 店铺推荐位剔除


def test_suning_images_from_src_large():
    """苏宁：真图在 src-large / src-medium（src 是本地/占位），_800w_800h 尺寸后缀去除；
    推荐位 / 二维码等非商品图剔除。"""
    html = """
    <html><body>
      <div class="proinfo-title"><h1 id="itemDisplayName">联想小新Air14</h1></div>
      <div class="proinfo-left"><div id="imgZoom" class="imgzoom"><div class="imgzoom-thumb"><ul>
        <li><a href="javascript:;"><img src="https://product.suning.com/x_files/s.gif" \
src-large="//imgservice.suning.cn/uimg1/b2c/image/abc123.png_800w_800h_4e" \
src-medium="//imgservice.suning.cn/uimg1/b2c/image/abc123.png_800w_800h_4e"></a></li>
      </ul></div></div></div>
      <div id="J-procon-desc" class="prod-detail-container">\
<img src="//imgservice.suning.cn/uimg1/b2c/image/detail9.jpg_800w_800h_4e"></div>
      <a class="product-img"><img src="//imgservice.suning.cn/uimg1/b2c/image/rec-noise.png_800w_800h_4e"></a>
    </body></html>
    """
    p = extract_product(html, "https://product.suning.com/0000000000/1.html")
    urls = p["imageUrls"]
    assert any(u == "https://imgservice.suning.cn/uimg1/b2c/image/abc123.png" for u in urls)  # src-large 真图去尺寸后缀
    assert not any("_800w_800h" in u for u in urls)
    assert any("detail9.jpg" in u for u in urls)  # 图文详情图
    assert not any("rec-noise" in u for u in urls)  # 推荐位剔除


def test_vip_images_from_data_original():
    """唯品会：真图在 data-original（src 是本地/占位），_420x420_90 尺寸后缀与
    _750x8000_85.jpg!85.webp 格式尾巴归一化；评论图 / 推荐位 / 二维码剔除。"""
    html = """
    <html><body>
      <div class="M-pic"><div id="J-mer-ImgReview"><div class="show-midpic">
        <a class="J-mer-bigImgZoom"><img class="slide-mid-pic lazy" src="./x_files/08c3.jpg" \
data-original="//h2.appsimg.com/a.appsimg.com/upload/merchandise/pdcvis/679901/2025/1017/5/08c3fa71-aaaa_420x420_90.jpg"></a>
      </div></div>
      <div id="J-sImg-wrap" class="pic-slider-wrap"><div id="J-img-content">
        <div class="pic-slider-items"><img class="J-mer-smallImg" src="./x_files/08c3.jpg" \
data-original="//h2.appsimg.com/a.appsimg.com/upload/merchandise/pdcvis/679901/2025/1017/5/08c3fa71-aaaa_420x420_90.jpg"></div>
      </div></div></div>
      <div class="dc-img"><div class="dc-img-detail"><div class="img-6xx-bg">
        <img class="img-detail-images" src="./x_files/59b9.jpg" \
data-original="https://h2.appsimg.com/a.appsimg.com/upload/merchandise/pdcvis/679901/2025/1017/44/59b928fc-bbbb_750x8000_85.jpg!85.webp"></div></div></div>
      <div class="re-product"><img src="//h2.appsimg.com/a.appsimg.com/upload/rec-noise_420x420_90.jpg"></div>
      <div class="comment-pic"><img src="//h2.appsimg.com/a.appsimg.com/upload/comment-noise_420x420_90.jpg"></div>
      <img class="J_qrcode_img" data-original="//b.appsimg.com/2016/06/17/863/1466134037230.jpg">
    </body></html>
    """
    p = extract_product(html, "https://detail.vip.com/detail-679901-1.html")
    urls = p["imageUrls"]
    assert any(u.endswith("08c3fa71-aaaa.jpg") for u in urls)  # data-original 主图去尺寸后缀
    assert any(u.endswith("59b928fc-bbbb.jpg") for u in urls)  # 详情图去尺寸后缀与 !85.webp 尾巴
    assert not any("_420x420" in u or "_750x8000" in u or "!85" in u for u in urls)
    assert not any(k in u for u in urls for k in ("rec-noise", "comment-noise", "1466134037230"))


def test_rakuten_itemprop_price_and_shopname_json():
    """乐天：EUC-JP 页面无统一类名，价格走 span#itemPrice，商品名走 <title>（去【楽天市場】/店名），
    店铺名在内嵌 JS 的 shopName，商品图来自 <meta itemprop="image">。"""
    html = """
    <html><head>
      <meta itemprop="price" content="49973">
      <meta itemprop="priceCurrency" content="JPY">
      <meta itemprop="image" content="https://tshop.r10s.jp/angle/cabinet/x/4550133251924_1.jpg">
      <title>【楽天市場】ダイワ 電動リール '23 レオブリッツ S500JP：釣具のアングル 楽天市場</title>
    </head><body>
      <span id="itemPrice">49,973円</span>
      <div class="item_desc">ダイワ 電動リール レオブリッツ S500JP 4号 ハイギア</div>
      <script>var grp15 = {"shopName":"釣具のアングル　楽天市場店"};</script>
    </body></html>
    """
    p = extract_product(html, "https://item.rakuten.co.jp/angle/4550133251924/")
    assert p["platformProfile"] == "rakuten"
    assert p["name"] == "ダイワ 電動リール '23 レオブリッツ S500JP"
    assert p["price"] == "¥49,973"
    assert p["seller"] == "釣具のアングル 楽天市場店"
    assert any("4550133251924_1.jpg" in u for u in p["imageUrls"])


def test_mercari_datatestid_price_seller_and_related_excluded():
    """Mercari（二手 C2C）：价格/卖家在 data-testid 锚点里（多 span 拆开需拼接），
    商品图在 item-detail-container 内，「おすすめ」推荐位（related-item-grid）整块排除。"""
    html = """
    <html><head><script type="application/ld+json">
    {"@type":"Product","name":"Nintendo Switch アーシャのアトリエ DX",
     "image":["https://static.mercdn.net/item/detail/orig/photos/m15344624336_1.jpg?1792565122"]}
    </script></head><body>
      <div id="item-detail-container">
        <img src="https://static.mercdn.net/item/detail/orig/photos/m15344624336_1.jpg?1792565122">
        <div data-testid="price"><span class="currency">¥</span><span>3,700</span></div>
        <div data-testid="seller-link" aria-hidden="true">
          <figure><img alt="avatar" src="./x_files/503842446.jpg"></figure>
          <div><p class="merText body__5616e150 primary__5616e150 bold__5616e150">しろろろろ</p></div>
        </div>
      </div>
      <div id="related-item-grid"><img src="https://static.mercdn.net/item/detail/orig/photos/m999_1.jpg"></div>
    </body></html>
    """
    p = extract_product(html, "https://jp.mercari.com/item/m15344624336")
    assert p["platformProfile"] == "mercari"
    assert p["price"] == "¥3,700"
    assert p["seller"] == "しろろろろ"
    urls = p["imageUrls"]
    assert any(u.endswith("m15344624336_1.jpg") for u in urls)
    assert not any("m999_1.jpg" in u for u in urls)  # 推荐位图被排除
    assert not any("_files/" in u for u in urls)  # 卖家头像（网页另存本地资源）不进图集


def test_coupang_tw_class_price_and_thumbnail_upscale():
    """酷澎：标题 h1.product-title，价格取 DOM 大号价（twc-text-[22px]），卖家在「판매자」表格，
    品牌馆标识（brandshop-link）判官方；缩略图去掉 /thumbnails/remote/<尺寸>/ 取原图。"""
    html = """
    <html><body>
      <h1 class="product-title">쿠첸 스테인리스 가열식 가습기 3L</h1>
      <div class="twc-text-[22px] twc-font-bold twc-text-red-500">134,410원</div>
      <div class="product-detail-content">
        <img src="https://thumbnail.coupangcdn.com/thumbnails/remote/230x230ex/image/retail/images/1.jpg">
      </div>
      <table><tbody><tr><th>판매자</th><td>쿠팡</td></tr></tbody></table>
      <span class="brandshop-link">브랜드관</span>
    </body></html>
    """
    p = extract_product(html, "https://www.coupang.com/vp/products/123456")
    assert p["platformProfile"] == "coupang"
    assert p["name"] == "쿠첸 스테인리스 가열식 가습기 3L"
    assert p["price"] == "₩134,410"
    assert p["seller"] == "쿠팡"
    assert p["officialStore"] is True
    assert any("thumbnails/remote/image/" in u for u in p["imageUrls"])
    assert not any("230x230ex" in u for u in p["imageUrls"])


def test_lazada_v2_fields_and_gallery_upscale():
    """Lazada（PDP v2）：标题/品牌/卖家/价格都用 v2 类名前缀；价格只有纯数字时按画像币种补 RM；
    图集 URL 去掉 _720x720q80.jpg_.webp 尺寸/格式变体取原图；卖家名不再与品牌文本串接。"""
    html = """
    <html><body>
      <div class="pdp-mod-product-badge-title">MamyPoko Air Fit Marshmallow Diapers NB90</div>
      <div class="pdp-v2-product-price-content-salePrice">57.90</div>
      <div class="pdp-product-brand-v2">
        <span class="pdp-product-brand-v2__name">Brand: </span>
        <a class="pdp-product-brand-v2__brand-link" href="https://www.lazada.com.my/mamypoko/">MamyPoko</a>
      </div>
      <div class="seller-name-v2__detail">
        <a class="seller-name-v2__detail-name">MamyPoko Official Store</a>
      </div>
      <div class="seo-gallery">
        <img src="https://img.lazcdn.com/g/p/020dca029b4a79792c768f524d888545.jpg_720x720q80.jpg_.webp">
      </div>
    </body></html>
    """
    p = extract_product(html, "https://www.lazada.com.my/products/p-i217744271.html")
    assert p["platformProfile"] == "lazada"
    assert p["name"] == "MamyPoko Air Fit Marshmallow Diapers NB90"
    assert p["price"] == "RM57.90"
    assert p["brand"] == "MamyPoko"
    assert p["seller"] == "MamyPoko Official Store"
    assert any(u.endswith("020dca029b4a79792c768f524d888545.jpg") for u in p["imageUrls"])
    assert not any("_720x720q80" in u for u in p["imageUrls"])


def test_used_platform_mercari_relaxes_ip_and_pricing():
    """二手平台（Mercari）从宽：品牌商标 / 误导性价格类命中降为 Low 并标注二手语境；
    其他平台不受影响，非该两类命中的严重度保持不变。"""
    ip_finding = {"id": "F1", "title": "敏感词命中：Pokemon", "match": "Pokemon",
                  "category": "IP / Trademark", "severity": "High", "description": "x", "source": "product_title"}
    med_finding = {"id": "F2", "title": "医疗功效声称（中文）", "match": "治疗失眠",
                   "category": "Restricted claims", "severity": "High", "description": "y", "source": "bullets"}

    relaxed = review._relax_used_platform([ip_finding, med_finding], "Mercari")
    assert relaxed[0]["severity"] == "Low"
    assert relaxed[0]["usedPlatform"] is True
    assert relaxed[1]["severity"] == "High"  # 医疗功效不在放宽范围

    same = review._relax_used_platform([dict(ip_finding)], "Amazon")
    assert same[0]["severity"] == "High"  # 非二手平台不降级


def test_domestic_platforms_title_price_seller():
    """1688 / 苏宁 / 唯品会：标题、价格（含拆分币种符号 / 按钮内价格）、卖家抽取。"""
    html_1688 = """
    <html><body>
      <div id="productTitle"><div class="module-od-title"><div class="title-content"><h1>铁皮棘轮套装</h1></div></div></div>
      <div id="mainPrice" class="module-od-main-price"><span class="currency-unit">¥</span><span class="currency">50</span></div>
      <div class="shop-company-name">宁波航升工具有限公司</div>
    </body></html>
    """
    p = extract_product(html_1688, "https://detail.1688.com/offer/1.html")
    assert p["name"] == "铁皮棘轮套装"
    assert p["price"] == "¥50"
    assert p["seller"] == "宁波航升工具有限公司"

    html_suning = """
    <html><body>
      <div class="proinfo-title"><h1 id="itemDisplayName">联想小新Air14</h1></div>
      <div id="mainPrice" class="price-container"><dl class="price-promo"><li><dt>\
<span id="promPriceText">易购价</span></dt><dd>\
<span class="mainprice"><i>¥</i>5999.<span>00</span></span></dd></li></dl></div>
      <div class="header-shop-inline"><a class="header-shop-name">联想苏宁自营旗舰店</a></div>
    </body></html>
    """
    p2 = extract_product(html_suning, "https://product.suning.com/0000000000/1.html")
    assert p2["name"] == "联想小新Air14"
    assert p2["price"] == "¥5999"  # ¥ 与数值被拆成多个节点，归并后拼接
    assert p2["seller"] == "联想苏宁自营旗舰店"
    assert p2["officialStore"] is True

    html_vip = """
    <html><body>
      <div class="pib-title"><span class="pib-vendor-vipsale">唯品自营</span>\
<p class="pib-title-detail" title="艾莎女童闪灯鞋">艾莎女童闪灯鞋</p></div>
      <button type="submit" id="J-cartAdd-submit">\
<span class="finalPrice_price" title="92">¥92<span class="price_suff"></span></span></button>
    </body></html>
    """
    p3 = extract_product(html_vip, "https://detail.vip.com/detail-679901-1.html")
    assert p3["name"] == "艾莎女童闪灯鞋"
    assert p3["price"] == "¥92"  # 价格位于加购按钮（chrome）内仍应采集
    assert p3["seller"] == "唯品自营"


def test_suning_platform_ad_stripped_before_scan():
    """苏宁页头/页脚的平台推广文案（扫一扫/下载APP/关注公众号）不应进入送审文本。"""
    from app.pipeline.fetch import _filter_chrome

    ad = "扫一扫 下载苏宁易购APP 关注苏宁推客公众号 自购省钱·分享赚钱 扫一扫 下载苏宁金融APP"
    assert _filter_chrome(ad) == ""  # 整句都是平台广告，直接清空

    # 广告与商品正文混排：只剥离广告，保留正文
    mixed = "联想小新Air14 14英寸轻薄本。扫一扫 下载苏宁易购APP 关注苏宁推客公众号。"
    cleaned = _filter_chrome(mixed)
    assert "联想小新Air14" in cleaned
    assert not any(k in cleaned for k in ("扫一扫", "公众号", "APP", "自购省钱"))

    # 剥离后送审不应再触发「联系方式/外链」规则（平台的锅不该算到商品头上）
    findings = rules.scan_text(cleaned, "page_text", lambda: "F1")
    assert not any(f["title"] == "Contact info / external link in listing" for f in findings)


def test_walmart_field_regex_and_price():
    """Walmart Atomic 设计系统：价格/品牌/卖家从 data-*/itemprop 锚点取名。"""
    html = """
    <html><body><main id="product-description-section">
      <h1 id="main-title">REDTIGER Dash Cam Front and Rear</h1>
      <span itemprop="price" data-seo-id="hero-price">Now $169.99</span>
      <a data-seo-id="brand-name" href="/brand/redtiger">Visit the REDTIGER Store</a>
      <a data-testid="seller-name-link" href="/global/seller/102833292">Redtiger Official</a>
    </main></body></html>
    """
    p = extract_product(html, "https://www.walmart.com/ip/REDTIGER/12345678")
    assert p["platformProfile"] == "walmart"
    assert p["name"] == "REDTIGER Dash Cam Front and Rear"
    assert p["price"] == "$169.99"  # "Now $169.99" 里的 "Now" 不作为币种前缀
    assert p["brand"] == "REDTIGER"
    assert p["seller"] == "Redtiger Official"
    assert p["officialStore"] is True


def test_etsy_jsonld_and_carousel_images():
    """Etsy：字段走 JSON-LD，店铺名走 /shop/ 链接，主图 il_* 尺寸折叠并升级 il_fullxfull。"""
    html = """
    <html><head><script type="application/ld+json">
    {"@type":"Product","name":"Beeswax Menorah","brand":{"name":"MileEnd"},
     "offers":{"@type":"Offer","price":"408.85","priceCurrency":"HKD"},
     "image":"https://i.etsystatic.com/1/r/il/aaa/1/il_794xN.1_abc.jpg"}
    </script></head><body>
      <div id="content-toggle-product-details-read-more"><p>Hand dipped beeswax menorah candle for Hanukkah gift sets</p></div>
      <a href="https://www.etsy.com/hk-en/shop/MileEndSoapandCandle?ref=x">MileEnd</a>
      <div class="image-carousel-container">
        <img class="carousel-image" src="https://i.etsystatic.com/1/r/il/aaa/1/il_794xN.1_abc.jpg">
        <img class="carousel-image" src="https://i.etsystatic.com/1/r/il/aaa/1/il_1588xN.1_abc.jpg">
      </div>
      <div class="v2-listing-card__info"><img src="https://i.etsystatic.com/9/r/il/zzz/2/il_170x135.2_zz.jpg"></div>
    </body></html>
    """
    p = extract_product(html, "https://www.etsy.com/listing/260343047/beeswax-menorah")
    assert p["platformProfile"] == "etsy"
    assert p["name"] == "Beeswax Menorah"
    assert p["price"] == "HKD 408.85"
    assert p["seller"] == "MileEndSoapandCandle"
    urls = p["imageUrls"]
    assert any(u.endswith("il_fullxfull.1_abc.jpg") for u in urls)
    assert not any("il_794xN" in u or "il_1588xN" in u for u in urls)  # 同图不同尺寸折叠
    assert not any("2_zz" in u for u in urls)  # 推荐卡（v2-listing-card）图被排除


def test_aliexpress_hash_class_and_js_gallery():
    """AliExpress：哈希类名用前缀匹配，主图集从页面 JS 的 imagePathList 补全。"""
    html = """
    <html><body>
      <div class="title--wrap--UUHae_g"><h1>Earphone Clip Wireless Bluetooth</h1></div>
      <div class="price-default--current--F8OlYIo">HK$8.72</div>
      <div class="store-info--name--E2VWTyv"><a data-pl="store-name">HHxing Store</a></div>
      <div id="product-description" class="description--product-description--Mjtql28">
        Wireless bone conduction earphones TWS design noise cancelling built-in mic
      </div>
    </body></html>
    <script>window.runParams={"imagePathList":["https://ae-pic-a1.aliexpress-media.com/kf/Sabc.jpg","https://ae-pic-a1.aliexpress-media.com/kf/Sdef.jpg"]};</script>
    """
    p = extract_product(html, "https://www.aliexpress.com/item/1005006123456789.html")
    assert p["platformProfile"] == "aliexpress"
    assert p["name"] == "Earphone Clip Wireless Bluetooth"
    assert p["price"] == "HK$8.72"
    assert p["seller"] == "HHxing Store"
    assert any(u.endswith("/Sabc.jpg") for u in p["imageUrls"])
    assert any(u.endswith("/Sdef.jpg") for u in p["imageUrls"])


def test_temu_js_data_and_recommend_excluded():
    """Temu：标题/价格走 DOM，店铺与图集从 window.rawData 补全；推荐位商品图被排除。"""
    html = """
    <html><body>
      <h1 class="HZ_BBbqn">TWS A9 Pro Earbuds</h1>
      <div id="goods_price"><span>R$35,81</span></div>
      <div id="goodsDetail">Rechargeable Battery with ANATEL Approval Number for wireless use</div>
      <div id="goodsRecommend" class="js-goods-list">
        <img src="https://img.kwcdn.com/local-image/s132/rec/rec-a_1024x1024.png">
      </div>
    </body></html>
    <script>window.rawData={"goods":{"goodsName":"TWS A9 Pro Earbuds","minOnSalePriceStr":"R$35,81",
      "gallery":[{"url":"https:\\u002F\\u002Fimg.kwcdn.com\\u002Flocal-image\\u002Fs132\\u002Fg\\u002Fg1_1024x1024.png"}]},
      "mallModule":{"data":{"mallData":{"mallName":"MIXSHOP"}}}};</script>
    """
    p = extract_product(html, "https://www.temu.com/g-6010998765.html")
    assert p["platformProfile"] == "temu"
    assert p["name"] == "TWS A9 Pro Earbuds"
    assert p["price"] == "R$35,81"
    assert p["seller"] == "MIXSHOP"
    assert any("g1_1024x1024.png" in u for u in p["imageUrls"])
    assert not any("rec-a_1024x1024" in u for u in p["imageUrls"])  # 推荐位图被排除


def test_flipkart_jsonld_preferred_over_dom_noise():
    """Flipkart：h1 带「... more」尾巴、首个 ₹ 是推荐位划线价、DOM srcset 全是推荐位商品图；
    商品名/品牌/价格/图集以 JSON-LD 为准，DOM 图全跳过。"""
    html = """
    <html><head><script type="application/ld+json">
    {"@type":"Product","name":"Portronics 20000 mAh 22.5 W Compact Power Bank",
     "brand":{"name":"Portronics"},
     "offers":{"@type":"Offer","price":1099,"priceCurrency":"INR"},
     "image":["https://rukmini1.flixcart.com/image/1500/1500/x/power-bank/original-aaa.jpeg"]}
    </script></head><body>
      <span class="rec">₹1,199</span>
      <h1 class="v1zwn21n">Portronics 20000 mAh 22.5 W Compact Power Bank... more</h1>
      <img src="https://rukminim2.flixcart.com/image/200/200/rec-noise.jpeg">
    </body></html>
    """
    p = extract_product(html, "https://www.flipkart.com/x/p/itm123")
    assert p["platformProfile"] == "flipkart"
    assert p["name"] == "Portronics 20000 mAh 22.5 W Compact Power Bank"
    assert p["price"] == "₹1099"  # JSON-LD 主价，非推荐位划线价 ₹1,199
    assert p["brand"] == "Portronics"
    urls = p["imageUrls"]
    assert any(u.endswith("original-aaa.jpeg") for u in urls)
    assert not any("rec-noise" in u for u in urls)  # DOM 推荐位图跳过
    assert all("/image/1500/1500/" in u for u in urls)  # 图床尺寸段归一到 1500


def test_allegro_js_seller_and_extensionless_gallery():
    """Allegro：价格/卖家在内嵌 JSON（priceString / sellerName），商品图集在 JSON-LD ImageObject
    与内嵌 JSON images（URL 无扩展名，按域名放行），DOM s400 推荐位图跳过。"""
    html = """
    <html><head><script type="application/ld+json">
    {"@type":"Product","name":"Router TP-Link Archer MR200 OUTLET","brand":"TP-Link",
     "image":[{"@type":"ImageObject",
       "url":"https://a.allegroimg.com/original/11aad3/ea9b/Router-TP-Link-Archer-MR200-OUTLET"}]}
    </script></head><body>
      <h1 class="mp4t_0">Router TP-Link Archer MR200 OUTLET</h1>
      <img src="https://a.allegroimg.com/s400/rec/rec-noise">
    </body></html>
    <script>window.__data={"price":{"priceString":"245,00 zł"},"sellerName":"grupamorele",
      "images":[{"url":"https:\\u002F\\u002Fa.allegroimg.com\\u002Foriginal\\u002F11aad3\\u002Fea9b\\u002FRouter-TP-Link-Archer-MR200-OUTLET"}]};</script>
    """
    p = extract_product(html, "https://allegro.pl/oferta/router-tp-link-archer-mr200-1210002609364")
    assert p["platformProfile"] == "allegro"
    assert p["name"] == "Router TP-Link Archer MR200 OUTLET"
    assert p["price"] == "245,00 zł"
    assert p["brand"] == "TP-Link"
    assert p["seller"] == "grupamorele"
    urls = p["imageUrls"]
    assert any(u == "https://a.allegroimg.com/original/11aad3/ea9b/Router-TP-Link-Archer-MR200-OUTLET" for u in urls)
    assert sum(1 for u in urls if "allegroimg.com" in u) == 1  # JSON-LD 与 JSON 图集折叠成一张
    assert not any("s400" in u or "rec-noise" in u for u in urls)


def test_mercadolibre_datazoom_gallery_and_seller_json():
    """MercadoLibre：主价走 <meta itemprop=price> + 画像币种补 MX$；卖家在内嵌 JSON seller_name；
    图集从画廊 data-zoom 与 JSON-LD 取，D_Q_NP / 2X 前缀与单字母后缀归一为原图 -O。"""
    html = """
    <html><head>
      <meta itemprop="price" content="1305.40">
      <script type="application/ld+json">
      {"@type":"Product","name":"Kit Juego De Dados Llaves Y Puntas 216 Pzas","brand":"Kroner",
       "offers":{"price":1305.4,"priceCurrency":"MXN"},
       "image":"https://http2.mlstatic.com/D_NQ_NP_802421-MLA113146109585_062026-O.webp"}
      </script></head><body>
        <h1 class="ui-pdp-title">Kit Juego De Dados Llaves Y Puntas 216 Pzas</h1>
        <div class="ui-pdp-gallery">
          <img src="https://http2.mlstatic.com/x_files/s.gif"
               data-zoom="https://http2.mlstatic.com/D_NQ_NP_2X_802421-MLA113146109585_062026-F.webp">
        </div>
        <span>Tienda oficial</span>
        <script>{"seller_name":"Kroner","official_store_id":71826}</script>
      </body></html>
    """
    p = extract_product(html, "https://articulo.mercadolibre.com.mx/MLM-37505789-x-_JM")
    assert p["platformProfile"] == "mercadolibre"
    assert p["name"] == "Kit Juego De Dados Llaves Y Puntas 216 Pzas"
    assert p["price"] == "MX$1305.40"
    assert p["brand"] == "Kroner"
    assert p["seller"] == "Kroner"
    assert p["officialStore"] is True
    urls = p["imageUrls"]
    assert any(u == "https://http2.mlstatic.com/D_NQ_NP_802421-MLA113146109585_062026-O.webp" for u in urls)
    assert sum(1 for u in urls if "MLA113146109585" in u) == 1  # 2X/-F 变体折叠为 -O 原图


def test_otto_jsonld_price_entity_and_dom_skipped():
    """OTTO：首个 h1 是 Shadow DOM 样式噪声，字段以 JSON-LD 为准；
    价格从 retail-price__value_original 取（&nbsp; 解实体并归一空格），DOM 推荐位图跳过。"""
    html = """
    <html><head><script type="application/ld+json">
    {"@type":"Product","name":"Huawei FreeArc Open-Ear-Kopfhörer","brand":{"name":"Huawei"},
     "offers":{"price":"74.43","priceCurrency":"EUR"},
     "image":["https://i.otto.de/i/otto/aaa-1/a.jpg?$formatz$","https://i.otto.de/i/otto/bbb-2/b.jpg?$formatz$"]}
    </script></head><body>
      <h1 class="pdp_short-info">shadow-dom-style-noise</h1>
      <span class="js_pdp_price__retail-price__value_original oc-headline-300">74,43&nbsp;€</span>
      <img src="https://i.otto.de/i/otto/rec/rec-noise.jpg?$tile_portrait$">
    </body></html>
    """
    p = extract_product(html, "https://www.otto.de/p/huawei-freearc-open-ear-kopfhoerer-S0H1N0AB/")
    assert p["platformProfile"] == "otto"
    assert p["name"] == "Huawei FreeArc Open-Ear-Kopfhörer"
    assert p["price"] == "74,43 €"
    assert p["brand"] == "Huawei"
    urls = p["imageUrls"]
    assert len(urls) == 2
    assert all("i.otto.de" in u for u in urls)
    assert not any("$formatz$" in u or "rec-noise" in u for u in urls)  # 去掉尺寸预设 query，DOM 图跳过


def test_zalando_productgroup_and_price_container():
    """Zalando：商品名/品牌/图集在 JSON-LD ProductGroup，价格在 data-testid=pdp-price-container；
    图床 ?imwidth=N 统一升为 1800 大图，DOM 图跳过。"""
    html = """
    <html><head><script type="application/ld+json">
    {"@type":"ProductGroup","name":"COMBAT APRON LACEUP  - Boat shoes - mocha/turkish coffee",
     "brand":{"name":"Calvin Klein"},
     "image":["https://img01.ztat.net/article/spp-media-p1/aaa/bbb.jpg?imwidth=200&filter=packshot"]}
    </script></head><body>
      <h1 class="voFjEy">COMBAT APRON LACEUP  - Boat shoes - mocha/turkish coffee</h1>
      <div class="hD5J5m" data-testid="pdp-price-container">£126.00</div>
      <img src="https://img01.ztat.net/rec/rec-noise.jpg?imwidth=200">
    </body></html>
    """
    p = extract_product(html, "https://www.zalando.co.uk/calvin-klein-combat-apron-laceup-ck215b00t-a12.html")
    assert p["platformProfile"] == "zalando"
    assert p["name"] == "COMBAT APRON LACEUP - Boat shoes - mocha/turkish coffee"  # 连续空格归一
    assert p["price"] == "£126.00"
    assert p["brand"] == "Calvin Klein"
    urls = p["imageUrls"]
    assert any(u == "https://img01.ztat.net/article/spp-media-p1/aaa/bbb.jpg?imwidth=1800&filter=packshot" for u in urls)
    assert not any("rec-noise" in u for u in urls)


def test_ozon_gallery_only_and_card_price():
    """Ozon：商品名/品牌在 JSON-LD，价格取 DOM 卡片价（tsHeadline600Large，₽），卖家在 /seller/ 链接文案；
    图集只收幻灯主图（img class pdp_x8），尺寸段 wc100 去为原图；推荐位商品图与 cms 徽章不入集。"""
    html = """
    <html><head><script type="application/ld+json">
    {"@type":"Product","name":"Зарядка для iPhone Lightning, 25W","brand":"vsp",
     "offers":{"@type":"Offer","price":"912","priceCurrency":"RUB"},
     "image":"https://ir.ozone.ru/s3/multimedia-1-2/15326353514.jpg","sku":"2545644574"}
    </script></head><body>
      <h1 class="pdp_j3b tsHeadline550Medium">Зарядка для iPhone</h1>
      <div class="pdp_i0b"><span class="tsHeadline600Large">825\u2009₽</span></div>
      <div class="pdp_at0"><div class="pdp_x0 pdp_x7"><div class="pdp_x2">
        <img src="./x_files/15326353514.webp" \
srcset="https://ir.ozone.ru/s3/multimedia-1-2/wc100/15326353514.jpg 2x" class="pdp_x8 b95_4_3-a">
      </div></div></div>
      <a href="https://www.ozon.ru/seller/axie/" class="pdp_a7e"><img src="./x_files/logo.webp"></a>
      <a href="https://www.ozon.ru/seller/axie/" class="pdp_e9a">Зарядка Axie</a>
      <div data-widget="tileGridDesktop">
        <img srcset="https://ir.ozone.ru/s3/multimedia-1-b/wc1000/11111111111.jpg 2x" class="b95_4_3-a"></div>
      <img srcset="https://ir.ozone.ru/s3/cms/d2/t26/wc400/logo_ozon_1.png 2x" class="b95_4_3-a">
    </body></html>
    """
    p = extract_product(html, "https://www.ozon.ru/product/zaryadka-dlya-iphone-2545644574/")
    assert p["platformProfile"] == "ozon"
    assert p["name"] == "Зарядка для iPhone Lightning, 25W"
    assert p["price"] == "825 ₽"  # DOM 卡片价，非 JSON-LD 原价 RUB 912
    assert p["brand"] == "vsp"
    assert p["seller"] == "Зарядка Axie"
    urls = p["imageUrls"]
    assert any(u == "https://ir.ozone.ru/s3/multimedia-1-2/15326353514.jpg" for u in urls)  # wc100 去尺寸段取原图
    assert not any("wc100" in u or "wc1000" in u or "s3/cms" in u for u in urls)
    assert sum(1 for u in urls if "15326353514" in u) == 1  # JSON-LD 图与幻灯同图折叠成一张


def test_wildberries_datatestid_fields_and_gallery_only():
    """Wildberries（SPA）：商品名在 og:title（h1 是评分），价格/品牌/卖家在 data-testid 锚点；
    主图远程真图在 data-src-pb（缩略图 c246x328 升为 /images/big/），只取主图区，推荐位商品图不入集。"""
    html = """
    <html><head>
      <meta property="og:title" content="Камера видеонаблюдения уличная Wi-fi Ultra HD, PerfecTech">
      <meta property="og:image" \
content="https://mow-basket-cdn-25.geobasket.ru/vol1815/part181553/181553963/images/big/1.webp">
    </head><body>
      <div class="product-page productPage--PO2za" data-testid="181553963">
        <h1>4,8</h1>
        <span class="productLinePriceNow--YcL2F wallet--mhPE6"><span>2&nbsp;877&nbsp;₽</span></span>
        <a data-testid="product-breadcrumb-brand"><span class="mo-typography">PerfecTech</span></a>
        <a href="https://www.wildberries.ru/seller/1187926" data-testid="product-seller-link">
          <span class="supplierNameText--xtSnx">НовТех</span></a>
        <div class="swiper-slide miniatureSlide--Ckmah">
          <img data-src-pb="https://basket-12.wbbasket.ru/vol1815/part181553/181553963/images/c246x328/1.webp?picsUpdate=0" \
alt="Product image 1" src="./x_files/1.webp"></div>
        <div class="swiper-slide miniatureSlide--Ckmah">
          <img data-src-pb="https://basket-12.wbbasket.ru/vol1815/part181553/181553963/images/c246x328/2.webp?picsUpdate=0" \
alt="Product image 2" src="./x_files/2.webp"></div>
      </div>
      <div class="productCard">
        <img data-src-pb="https://basket-01.wbbasket.ru/vol111/part11183/11183938/images/c516x688/1.webp" alt="rec"></div>
    </body></html>
    """
    p = extract_product(html, "https://www.wildberries.ru/catalog/181553963/detail.aspx")
    assert p["platformProfile"] == "wildberries"
    assert p["name"] == "Камера видеонаблюдения уличная Wi-fi Ultra HD, PerfecTech"
    assert p["price"] == "2 877 ₽"
    assert p["brand"] == "PerfecTech"
    assert p["seller"] == "НовТех"
    urls = p["imageUrls"]
    assert any(u.startswith("https://basket-12.wbbasket.ru/vol1815/part181553/181553963/images/big/1.webp") for u in urls)
    assert not any("c246x328" in u or "c516x688" in u for u in urls)  # 尺寸段折叠为 /images/big/
    assert not any("vol111" in u for u in urls)  # 推荐位商品图剔除

