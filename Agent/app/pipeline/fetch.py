"""页面抓取与商品信息抽取（纯 stdlib 解析，无 bs4 依赖）。

按平台（Amazon / eBay / Shopee / Lazada / Walmart / Temu / AliExpress / Etsy / Rakuten / Mercari /
Coupang / Flipkart / Allegro / MercadoLibre / OTTO / Zalando / Shopify / 京东 / 淘宝 / 天猫 / 1688 / 苏宁 / 唯品会）适配真实页面结构：
- 平台专属的标题 / 价格 / 五点 / 描述 / 品牌 / 图片选择器；哈希类名（淘宝/天猫 CSS Module）用前缀匹配
- 无"五点说明"的平台用参数对（品牌：苹果）或描述里的 • 条目兜底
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
        "seller_ids": ["sellerProfileTriggerId", "merchant-info", "shipsFromSoldBy_feature_div", "tabular-buybox"],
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
        "desc_ids": ["viTabs_0_is", "desc_div"],
        "brand_classes": ["x-item-title__brand"],
        "seller_classes": ["x-sellercard-atf__info__about-seller", "mbg-nw"],
        "image_classes": ["ux-image-carousel-item", "vi-image-gallery"],
        "image_exclude_class_prefixes": ["fdbk", "feedback-media"],  # 买家反馈图不进商品图集
        "content_ids": ["CenterPanelInternal", "mainContent"],
        # Item specifics：--features 区内每个 col 是 <dt>标签</dt><dd>值</dd> 一对；
        # 值里带 infotip 气泡说明，只取前两段（标签+值）
        "pair_within_classes": ["ux-layout-section--features"],
        "pair_item_classes": ["ux-layout-section-evo__col"],
        "pair_first_two": True,
        "pair_item_exclude_class_prefixes": ["x-price-transparency-overlay"],
        "link_patterns": ["/itm/"],
    },
    # 沃尔玛（walmart.com，Atomic 设计系统，几乎只用 data-testid/data-seo-id，无稳定类名）：
    # 标题/描述有稳定 id；价格/品牌/卖家地址用 field_regex 从属性值里取；
    # 商品图全在 srcset（?odnHeight/odnWidth 是尺寸参数，去掉即原图）
    {
        "name": "walmart",
        "hosts": ["walmart."],
        "title_ids": ["main-title"],
        "desc_ids": ["product-description-section", "product-description"],
        # 主图/画廊在 hero 轮播（overflow-y-hidden 容器）；推荐位商品瓦片（ul.hidesb 横向滚动列表）非本商品图
        "primary_image_class_prefixes": ["overflow-y-hidden"],
        "image_exclude_class_prefixes": ["hidesb", "global-nav"],
        "content_ids": ["product-description-section", "about-this-item-section", "item-product-details"],
        # Atomic 设计系统无稳定类名：价格/品牌/卖家都在 data-*/itemprop 锚点的文本里
        "field_regex": {
            "price": r'itemprop="price"[^>]*>([^<]{1,40})<',
            "brand": r'data-seo-id="brand-name"[^>]*>([^<]{1,60})<',
            "seller": r'data-testid="seller-name-link"[^>]*>([^<]{1,60})<',
        },
        "link_patterns": ["/ip/"],
    },
    # AliExpress（aliexpress.com，CSS Module 哈希类名）：标题/价格/店铺用哈希前缀匹配，
    # 图文详情图 img.detail-desc-decorate-image；主图集在页面 JS 的 "imagePathList" 里
    # （浏览器另存后 DOM 主图 src 是本地占位图，不可用）
    {
        "name": "aliexpress",
        "hosts": ["aliexpress."],
        "title_class_prefixes": ["title--wrap--"],
        "price_class_prefixes": ["price-default--current--"],
        "desc_ids": ["product-description"],
        "desc_class_prefixes": ["description--product-description--"],
        "seller_class_prefixes": ["store-info--name--"],
        "primary_image_class_prefixes": ["detail-desc-decorate-image", "description--product-description--"],
        "content_ids": ["product-description"],
        "js_data": {"gallery": "imagePathList"},
        "link_patterns": ["/item/"],
    },
    # Etsy（etsy.com）：页面字段用 data-* 属性（buy box / JSON-LD Product），
    # 标题/价格/品牌/描述靠 JSON-LD 兜底；主图在 carousel-image（data-src-zoom-image 为 il_fullxfull 原图）；
    # 推荐卡（listing-card/v2-listing-card）与买家实拍（customer-photos-carousel）排除
    {
        "name": "etsy",
        "hosts": ["etsy."],
        "desc_ids": ["content-toggle-product-details-read-more"],
        "primary_image_class_prefixes": ["listing-page-image-carousel", "image-carousel-container", "carousel-image"],
        "image_exclude_class_prefixes": ["listing-card", "v2-listing-card", "js-merch-stash-check-listing", "customer-photos-carousel"],
        "content_ids": ["content-toggle-product-details-read-more"],
        # 店铺名从店铺链接 slug 取（etsy.com/.../shop/MileEndSoapandCandle）
        "seller_url_regex": r"/shop/([A-Za-z0-9_\-]+)",
        "link_patterns": ["/listing/"],
    },
    {
        "name": "shopee",
        "hosts": ["shopee."],
        "title_classes": ["product-title"],
        "price_classes": ["price"],
        # Shopee 的 li 多为导航/推荐位噪声，要点优先取描述里的 • 条目
        "prefer_desc_bullets": True,
        # 店铺名是哈希类名，改从店铺链接 slug 提取；官方店看 Mall 徽章节点
        "seller_url_regex": r"https?://shopee\.[a-z.]+/([a-z0-9_-]{3,40})(?:[?\"']|$)",
        "official_marker": "official-shop-new-badge",
        "image_exclude_class_prefixes": ["page-product__shop", "rating-media-list", "shopee-product-rating"],
        "content_ids": ["main"],
        "link_patterns": ["-i."],
    },
    # Lazada（lazada.*，2024+ PDP v2 结构）：旧的 pdp-price / pdp-product-description 类名已下线，
    # 标题/价格/品牌/卖家/详情都换成 v2 类名；主图集在 gallery-preview-panel-v2，
    # 真图还在 <noscript> 的 seo-gallery（img.lazcdn.com）与 JSON-LD image（my-test-11.slatic.net）
    {
        "name": "lazada",
        "hosts": ["lazada."],
        "title_class_prefixes": ["pdp-mod-product-badge-title"],
        "price_class_prefixes": ["pdp-v2-product-price-content-salePrice"],
        "brand_class_prefixes": ["pdp-product-brand-v2__brand-link"],
        "seller_class_prefixes": ["seller-name-v2__detail-name"],
        "desc_class_prefixes": ["pdp-product-desc-v2", "pdp-general-features"],
        "primary_image_class_prefixes": ["item-gallery-v2", "gallery-preview-panel-v2", "seo-gallery"],
        "image_exclude_class_prefixes": ["pdp-mod-product-badge"],  # LazMall 徽章图
        "content_class_prefixes": ["pdp-product-detail-v2", "pdp-product-desc-v2"],
        "currency": "RM",
        "link_patterns": ["-i", "/products/"],
    },
    # 乐天（item.rakuten.co.jp，页面是 EUC-JP 且高度商家自定义，无统一类名）：
    # 商品名走 og:title「【楽天市場】商品名：店舗名」；价格/商品图在 <meta itemprop="price|image">；
    # 店铺名在内嵌 JSON 的 "shopName"；描述在 span.item_desc（可能是富文本，内含参数表）
    {
        "name": "rakuten",
        "hosts": ["rakuten.co.jp"],
        "price_ids": ["itemPrice"],
        "desc_classes": ["item_desc"],
        "content_classes": ["item_desc"],
        "js_data": {"seller": "shopName"},
        # r3 类商家把品牌写在 item_desc 的 <table class="brand_info"> 里（ブランド：Mt.SUMI）
        "field_regex": {"brand": r"<th[^>]*>\s*ブランド\s*</th>\s*<td[^>]*>([^<]{1,60})"},
        "currency": "¥",
        "link_patterns": ["item.rakuten.co.jp"],
    },
    # Mercari（jp.mercari.com，二手 C2C；Next.js 流式渲染，无稳定类名）：
    # 商品名/描述/图片走 JSON-LD（@graph → Product）；价格/卖家靠 data-testid 锚点正则；
    # 商品图在 item-detail-container 内，「おすすめ」推荐位（related-item-grid）整块排除
    {
        "name": "mercari",
        "hosts": ["mercari."],
        "prefer_desc_bullets": True,  # 二手描述是「- 項目: 値」式的条目文本
        "primary_image_ids": ["item-detail-container"],
        "image_exclude_ids": ["item-grid", "related-item-grid"],
        "field_regex": {
            "price": r'data-testid="price"[^>]*>\s*<span class="currency">([^<]*)</span>\s*<span>([^<]*)</span>',
            "seller": r'data-testid="seller-link"[\s\S]{0,1500}?<p class="merText[^"]*">([^<]+)</p>',
        },
        "content_ids": ["item-detail-container"],
        "currency": "¥",
        "link_patterns": ["/item/"],
    },
    # 酷澎（coupang.com，Tailwind 风格的 twc- 动态类名）：标题 h1.product-title；
    # 价格取 DOM 大号红色价（twc-text-[22px]，同级还有折扣率/划线价须排除）；
    # 描述在 product-detail-content；卖家在「판매자」表格里；缩略图统一去掉 /remote/<尺寸>/ 段取原图
    {
        "name": "coupang",
        "hosts": ["coupang."],
        "title_classes": ["product-title"],
        "price_class_prefixes": ["twc-text-[22px]"],
        "desc_class_prefixes": ["product-detail-content"],
        "primary_image_class_prefixes": ["product-detail-content", "vendor-item"],
        "image_exclude_class_prefixes": ["also-bought", "rl-item"],  # 「이런건 어때요」推荐位
        "field_regex": {"seller": r"<th[^>]*>\s*판매자\s*</th>\s*<td[^>]*>([^<]{1,60})"},
        "official_marker": "brandshop-link",  # 品牌馆（hasBrandShop）标识
        "content_class_prefixes": ["product-detail-content"],
        "currency": "₩",
        "link_patterns": ["/vp/products/"],
    },
    # Temu（temu.com，全 JS 渲染，CSS Module 哈希类名）：标题/价格用稳定 id，
    # 商品数据（标题/价格/店铺/图库）在页面 JS 的 window.rawData 里（js_data）；
    # 商品图在元素背景图与懒加载 data-src（?imageView2/2/w/N 尺寸参数去掉即原图）
    {
        "name": "temu",
        "hosts": ["temu."],
        "title_classes": ["HZ_BBbqn"],
        "price_ids": ["goods_price"],
        "desc_ids": ["goodsDetail"],
        "primary_image_class_prefixes": ["goods-image-container", "_22_BWn2A", "_18lG-4NT", "_2R2avmPL"],
        # 推荐位（Explore your interests → goodsRecommend/js-goods-list）内商品瓦片图不是本商品图
        "image_exclude_class_prefixes": ["js-goods-list", "goodsRecommend"],
        "content_ids": ["goodsDetail", "goods_price"],
        "js_data": {"title": "goodsName", "price": "minOnSalePriceStr", "seller": "mallName", "gallery": "gallery"},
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
    # 京东（新版 PC 结构）：商品名只在 <title>（h1 是计算器挂件），参数区值在前标签在后
    {
        "name": "jd",
        "hosts": ["jd.com", "360buy"],
        "prefer_html_title": True,
        "price_classes": ["pc-component-price-root"],
        "seller_classes": ["top-shop-info"],
        "image_ids": ["spec-img"],
        "image_classes": ["zoom-img"],
        # 商品图（画廊缩略图 + 主图 stage）与图文详情（#detail-main 店铺装修楼层）区域内优先
        "primary_image_class_prefixes": ["image-carousel-track", "zoom-img", "shop-editor-floor"],
        "primary_image_ids": ["spec-img", "spec-n1", "detail-main"],
        # 买家评价区 / 最近感兴趣推荐 / 店铺热销分类 / 店内搜索热词等非商品图区域
        "image_exclude_class_prefixes": [
            "comment-root", "everyone-reviews", "waist-shop-classification", "hot-cate",
            "tool-pk-compare", "continuous-", "top-shop-info", "top-logo", "thumbnails-play-icon",
        ],
        "pair_within_class_prefixes": ["highlight-attrs"],
        "pair_item_classes": ["item"],
        "pair_swap": True,
        "link_patterns": ["item.jd.com"],
    },
    # 淘宝/天猫（CSS Module 哈希类名）：标题/参数类名按前缀匹配，<title> 兜底
    {
        "name": "taobao",
        "hosts": ["taobao."],
        "prefer_html_title": True,
        "price_classes": ["price-wrapper", "price-value"],
        "price_class_prefixes": ["highlightPrice--", "normalPrice--"],
        # 中文平台图文详情（descV8 组件）：文字进描述桶，图片照常收集
        "desc_class_prefixes": ["descV8-"],
        # 商品图：画廊（picGallery--/thumbnailPic--）与图文详情（descV8-）区域内优先
        "primary_image_class_prefixes": ["picGallery--", "thumbnailPic--", "descV8-"],
        "primary_image_ids": ["picGalleryEle", "imageTextInfo-container", "imageTextInfo-content"],
        # 买家评论区 / 问大家头像 / 店铺 Logo 与信用徽章等非商品图
        "image_exclude_class_prefixes": [
            "comments--", "Comment--", "imprItem--", "askAnswerItem--", "leftAvatar--",
            "shopIconImg--", "creditLevelIconImg--",
        ],
        "pair_item_class_prefixes": ["generalParamsInfoItem--"],
        # 重点参数区 DOM 是值在前、标签在后
        "pair_item_swap_class_prefixes": ["emphasisParamsInfoItem--"],
        "link_patterns": ["item.htm"],
    },
    {
        "name": "tmall",
        "hosts": ["tmall."],
        "prefer_html_title": True,
        "title_class_prefixes": ["MainTitle--", "mainTitle--", "ItemTitle--"],
        "price_class_prefixes": ["highlightPrice--", "normalPrice--"],
        "desc_class_prefixes": ["descV8-"],
        "primary_image_class_prefixes": ["picGallery--", "thumbnailPic--", "descV8-"],
        "primary_image_ids": ["picGalleryEle", "imageTextInfo-container", "imageTextInfo-content"],
        "image_exclude_class_prefixes": [
            "comments--", "Comment--", "imprItem--", "askAnswerItem--", "leftAvatar--",
            "shopIconImg--", "creditLevelIconImg--",
        ],
        "pair_item_class_prefixes": ["generalParamsInfoItem--"],
        "pair_item_swap_class_prefixes": ["emphasisParamsInfoItem--"],
        "link_patterns": ["detail.tmall.com", "item.htm"],
    },
    # 1688（detail.1688.com 详情页，Ant Design 风格）：标题/价格/公司名有稳定 id；
    # 图库与图文详情是模块容器，缩略图在元素 style 的背景图里（背景图通道），
    # 阿里图床后缀形如 .jpg_b.jpg（尺寸变体）与 .jpg_.webp（格式变体）
    {
        "name": "1688",
        "hosts": ["1688.com"],
        "title_ids": ["productTitle"],
        "price_ids": ["mainPrice"],
        "price_classes": ["offer-price", "offer-price-main"],
        "desc_ids": ["description"],
        "desc_classes": ["module-od-product-description", "html-description"],
        "seller_classes": ["shop-company-name"],
        "primary_image_ids": ["gallery", "description"],
        "primary_image_class_prefixes": [
            "module-od-picture-gallery", "od-picture-gallery-", "od-gallery-", "html-description",
        ],
        # 店铺店内商品推荐（offer-img）/ 猜你喜欢（recommend）/ 店铺导航图标等非本商品图
        "image_exclude_class_prefixes": [
            "module-od-shop-product-recommend", "recommend-gallery-turn-item-wrapper",
            "index_module_recommend", "offer-img", "shop-icon-list", "top-menu-logo-img",
            "user-action-icon-img", "od-shop-navigation", "shop-default",
        ],
        "content_ids": ["productTitle", "mainPrice", "description"],
        "link_patterns": ["detail.1688.com", "offer/"],
    },
    # 苏宁易购（product.suning.com）：标题/价格在稳定 id；主图与缩略图真图在
    # src-large / src-medium（src 只是本地/占位），图床后缀形如 _800w_800h_4e
    {
        "name": "suning",
        "hosts": ["suning.", "sunng."],
        "title_ids": ["itemDisplayName"],
        "price_ids": ["mainPrice"],
        "price_classes": ["mainprice"],
        "desc_ids": ["J-procon-desc"],
        "desc_classes": ["prod-detail-container"],
        "brand_classes": ["brand-name", "proinfo-brand"],
        "seller_classes": ["header-shop-name", "header-shop-inline"],
        "primary_image_ids": ["imgZoom", "bigImg", "J-procon-desc", "hwg-xz"],
        "primary_image_class_prefixes": ["imgzoom", "view-img", "prod-detail-container", "pro-detail-pics"],
        # 推荐位（product-img）/ 参数区图标（icon-img）/ 评价话题头像 / 店铺二维码等非商品图
        "image_exclude_class_prefixes": [
            "product-img", "icon-img", "topic-avatar", "rv-target-topic", "virtual-pic",
            "header-shop-qrcode", "identity-img", "idtycode-img", "storeimg", "store-address",
            "headimg", "b-img", "lose-img",
        ],
        "content_ids": ["mainPrice", "itemDisplayName", "J-procon-desc", "J-procon-param"],
        "link_patterns": ["product.suning.com"],
    },
    # 唯品会（detail.vip.com）：标题/品牌/价格类名稳定；真图在 data-original
    # （src 为占位/本地图），图床后缀形如 _420x420_90.jpg 与 _750x8000_85.jpg!85.webp
    {
        "name": "vip",
        "hosts": ["vip.com"],
        "title_classes": ["pib-title-detail"],
        "price_classes": ["finalPrice_price"],
        "brand_classes": ["J_brandName", "pib-title-class"],
        "seller_classes": ["pib-vendor-vipsale", "item-store-name"],
        "desc_classes": ["dc-img-detail", "detail-part2"],
        "primary_image_ids": ["J-mer-ImgReview", "J-sImg-wrap", "J-img-content", "dc-img-detail"],
        "primary_image_class_prefixes": [
            "pic-slider-items", "show-midpic", "slide-mid-pic", "J-mer-smallImg", "J-mer-bigImgZoom",
            "dc-img-detail", "img-detail-images", "img-6xx-bg", "pic-slider",
        ],
        # 热销好货/看了又看推荐（re-product/item-img）/ 买家评论图 / 分享二维码 / 颜色尺码小图等
        "image_exclude_class_prefixes": [
            "re-product", "item-img", "c-comment-", "comment-pic", "J_comment", "preview-comment-pic",
            "top-nav-pic", "qrcode-img", "J_qrcode_img", "g-qr-code-qrimg", "store-img",
            "color-pic-wrapper", "measure-pic-wrapper", "lable_img", "price_bgimg",
        ],
        "content_ids": ["J-mer-ImgReview", "J-detail-all-block", "M-productInfo", "dc-img-detail"],
        "link_patterns": ["detail.vip.com"],
    },
    # Flipkart（flipkart.com，全 CSS Module 哈希类名）：商品名/品牌/图集以 JSON-LD Product 为准
    # （h1 带「... more」尾巴，页面又夹带大量推荐位价格，首个 ₹ 常是推荐位划线价）；
    # 真实商品图在 rukmini1/rukminim2 的 /image/<宽>/<高>/ 路径，DOM srcset 里塞满推荐位商品图 → 只取 JSON-LD
    {
        "name": "flipkart",
        "hosts": ["flipkart."],
        "field_regex": {"price": r'"offers"\s*:\s*[\[{][\s\S]{0,200}?"price"\s*:\s*"?(\d+(?:[.,]\d+)*)"?'},
        "image_skip_dom": True,
        "currency": "₹",
        "link_patterns": ["/p/"],
    },
    # Allegro（allegro.pl，波兰站）：商品名/品牌/图集在 JSON-LD Product；
    # 价格/卖家在内嵌 JSON（"priceString":"245,00 zł" / "sellerName"）；
    # 商品图集在内嵌 JSON 的 "images":[{"url":...}]（DOM 里几乎全是推荐位商品图）→ 只取 JSON 图集
    {
        "name": "allegro",
        "hosts": ["allegro."],
        "field_regex": {
            "price": r'"priceString"\s*:\s*"([^"]{1,20})"',
            "seller": r'"sellerName"\s*:\s*"([^"]{1,60})"',
        },
        "js_data": {"gallery": "images"},
        "image_skip_dom": True,
        "currency": "zł",
        "link_patterns": ["/oferta/", "/produkt/"],
    },
    # MercadoLibre（mercadolibre.* / mercadolivre.*，拉美）：商品名/品牌在 JSON-LD，主价在 <meta itemprop="price">；
    # 商品图集在画廊 figure 的 data-zoom（D_NQ_NP_2X_<id>-F.webp，去 2X 换 -O 即原图）；
    # 卖家在内嵌 JSON 的 "seller_name"，官方店文案是「Tienda oficial」
    {
        "name": "mercadolibre",
        "hosts": ["mercadolibre.", "mercadolivre."],
        "title_classes": ["ui-pdp-title"],
        "image_attr_urls": ["data-zoom"],
        "field_regex": {"seller": r'"seller_name"\s*:\s*"([^"]{1,60})"'},
        "official_marker": "Tienda oficial",
        "currency": "MX$",
        "link_patterns": ["/p/", "/ML"],
    },
    # OTTO（otto.de，德国）：商品名/品牌/图集在 JSON-LD Product（首个 h1 是 Shadow DOM 样式噪声）；
    # 价格在 .js_pdp_price__retail-price__value_original（74,43 €）；页面其它 i.otto.de 图是推荐位
    {
        "name": "otto",
        "hosts": ["otto."],
        "field_regex": {"price": r"retail-price__value_original[^>]*>([^<]{1,20})<"},
        "image_skip_dom": True,
        "currency": "€",
        "link_patterns": ["/p/"],
    },
    # Zalando（zalando.*，欧洲，Next.js）：商品名/品牌/图集在 JSON-LD ProductGroup；
    # 价格在 data-testid="pdp-price-container"（£126.00）；图床 ztat.net 用 ?imwidth=N 控尺寸
    {
        "name": "zalando",
        "hosts": ["zalando."],
        "field_regex": {"price": r'data-testid="pdp-price-container"[\s\S]{0,800}?(£\s?[\d.,]+)'},
        "image_skip_dom": True,
        "currency": "£",
        "link_patterns": [".html"],
    },
    # Ozon（ozon.ru，俄罗斯）：商品名/品牌在 JSON-LD Product（JSON-LD image 只有一张）；
    # 完整画廊在 DOM——幻灯 img class 含 pdp_x8，srcset 走 ir.ozone.ru/s3/multimedia-*（wc/尺寸段去即原图）；
    # 价格在 .tsHeadline600Large（825 ₽ 卡片价），卖家在 /seller/<slug>/ 链接文案。
    # 页面塞满推荐位商品图（class 只有 b95_4_3-a / rpProduct_*，不同商品 id）与 cms 徽章（s3/cms/）→ 只取主图区
    {
        "name": "ozon",
        "hosts": ["ozon."],
        "field_regex": {
            "price": r'tsHeadline600Large"[^>]*>\s*([^<]{1,20}₽)',
            "seller": r'ozon\.ru/seller/[^"\s]+"[^>]*>([^<]{1,60})',
        },
        "primary_image_class_prefixes": ["pdp_x8"],
        "image_only_primary": True,
        "currency": "₽",
        "link_patterns": ["/product/", "/context/detail/id/"],
    },
    # Wildberries（wildberries.ru，俄罗斯，SPA）：商品名在 og:title（h1 是评分 "4,8"）；
    # 价格/品牌/卖家在 data-testid 锚点（productLinePriceNow / product-breadcrumb-brand / supplierNameText）；
    # 主图缩略图 img 本身无 class、容器 class 含 miniatureSlide，远程真图在 data-src-pb（basket-XX.wbbasket.ru，
    # /images/c<w>x<h>/ 去即 /images/big/ 原图）；src 被"网页另存"重写成本地 _files/。
    # 推荐位商品图也带 data-src-pb（不同 vol）→ 只取主图区，避免串入无关商品
    {
        "name": "wildberries",
        "hosts": ["wildberries."],
        "field_regex": {
            "price": r'productLinePriceNow[^>]*>\s*<span[^>]*>([^<]{1,20}₽)',
            "brand": r'product-breadcrumb-brand[^>]*>\s*<span[^>]*>([^<]{1,40})',
            "seller": r'supplierNameText--[A-Za-z0-9]+">([^<]{1,60})',
        },
        "image_attr_urls": ["data-src-pb"],
        "primary_image_class_prefixes": ["miniatureSlide"],
        "image_only_primary": True,
        "currency": "₽",
        "link_patterns": ["/catalog/", "detail.aspx"],
    },
]

# 网页模板（chrome）噪声：整句命中才剔除，避免误伤商品正文中的合规风险词
_CHROME_PHRASES = [
    "免费的产品支持", "实时电话/聊天", "制造商联系信息", "分步故障排除指南", "帮助视频",
    "加入购物车", "立即购买", "我的账户", "网站导航", "亚马逊联盟伙伴",
    "Amazon Export Sales", "free product support", "live phone/chat",
    "customer service", "add to cart", "buy now", "sign in", "create account",
]

# 平台自身的推广/导流文案（不是商品内容）：片段命中即从页面文本中剥离。
# 例：苏宁页头/页脚的"扫一扫 下载苏宁易购APP 关注苏宁推客公众号 自购省钱·分享赚钱 扫一扫 下载苏宁金融APP"，
# 这类"平台广告"里的"扫一扫/公众号/二维码"会被联系方式/外链规则误判成商品合规风险（平台的锅不该算到商品头上）。
_PLATFORM_AD_RE = re.compile(
    r"(扫一扫|扫码(?:下载|关注|购买|领取|立减)?|下载\s*[\w\u4e00-\u9fff]{0,8}APP|"
    r"关注\s*[\w\u4e00-\u9fff]{0,12}(?:公众号|服务号|小程序)|"
    r"自购省钱|分享赚钱|省钱\s*[·・]\s*赚钱|"
    r"苏宁(?:易购APP|金融APP|易购|金融|推客)|推客|"
    r"下载APP|关注公众号|扫码关注)",
    re.I,
)

# 无闭合标签的 void 元素：不入栈，否则栈错位、内容区域追踪失效
_VOID_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
})

# 内容直接丢弃的标签（脚本/样式/模板，非商品文案）
_SKIP_TAGS = frozenset({"style", "noscript", "template", "iframe", "svg", "canvas"})

# 交互 chrome 元素：其中的文本是按钮/链接，不是商品文案
_CHROME_TAGS = frozenset({"a", "button", "select", "option", "label"})

# 代码特征：一句里出现这些即判为代码而非文本
_CODE_MARKERS = (
    "{", "}", "function(", "=>", "csrf", "token", "window.", "document.",
    "__", "webpack", "gtag", "dataLayer", "onclick", "addEventListener",
)
_URL_ONLY = re.compile(r"^(https?://|www\.)\S+$", re.I)
_CSS_LINE = re.compile(r"^[.#@\w\-:,\s]+\{[^}]*\}$")
_SYMBOL_DENSE = re.compile(r"[=;{}()[\]<>\\]")


def _looks_like_code(sentence: str) -> bool:
    """判定一句文本是否是代码/技术串（CSS 规则、JS 片段、裸 URL、令牌）。"""
    s = sentence.strip()
    if not s:
        return True
    low = s.lower()
    if _URL_ONLY.match(s):
        return True
    if _CSS_LINE.match(s):
        return True
    hits = sum(1 for m in _CODE_MARKERS if m in low)
    if hits >= 2:
        return True
    # 符号密度高且几乎没有自然语言词 → 技术串
    symbols = len(_SYMBOL_DENSE.findall(s))
    if symbols >= 4 and symbols > len(s) * 0.15:
        return True
    return False

# 图片 URL 噪声：图标 / 精灵图 / 占位图不进下载与 OCR
# 末尾为阿里系用户内容（问大家头像 userheaderimgshow、默认头像 0-mytaobao、评价图 -0-rate、
# 店铺装修 shopmanager），这些是非商品图，不应进入商品图集；
# upload_aimg 是 Temu 的图标/广告位图床（商品图在 img.kwcdn.com/local-image 与 /product）；
# _files/ 是浏览器"网页另存"重写的本地资源目录（样例/离线页面），非线上真图
_IMAGE_DENY = re.compile(
    r"(icon|sprite|pixel|spacer|transparent|loading|arrow|blank|placeholder|grey-pixel|nav-|,SS\d|_AC_US\d{2,}_|_SX\d{1,2}_"
    r"|userheaderimgshow|sns_logo|0-mytaobao|shopmanager|-0-rate\.|upload_aimg|_files/)",
    re.I,
)

# 亚马逊同图多分辨率：data-a-dynamic-image 给同一张图列多个尺寸
# （._AC_UL320_ / ._SL1500_ / ._SX466_ / ._SR160,320_ 等），折叠尺寸标记后得到同一基名，
# 避免把同一张商品图按不同分辨率当多张下载。
_AMAZON_SIZE = re.compile(r"\._[^./]+_\.(jpg|jpeg|png|webp)$", re.I)

# 亚马逊完整画廊：页面 JS（ImageBlockATF / colorImages）按陈列顺序列出每张商品图的
# "hiRes"（无高清时只有 "large"）原图 URL；视频条目为 "hiRes":null，正则天然跳过。
_AMAZON_HIRES = re.compile(r'"hiRes"\s*:\s*"(https?://[^"]+\.(?:jpg|jpeg|png|webp))"', re.I)
_AMAZON_LARGE = re.compile(r'"large"\s*:\s*"(https?://[^"]+\.(?:jpg|jpeg|png|webp))"', re.I)

# 各平台同图多尺寸标记：折叠成同一键，避免一张图按分辨率重复下载
_EBAY_SIZE = re.compile(r"s-l\d{2,4}(?=\.)", re.I)          # eBay：s-l140 / s-l500 / s-l1600
_SHOPEE_SIZE = re.compile(r"@resize_w\d+[^.]*(?=\.)", re.I)  # Shopee：@resize_w797_nl
_TB_SIZE = re.compile(r"_\d{2,4}x\d{2,4}[^/]*$")             # 淘宝/天猫：.jpg_200x200q90.jpg
# 1688 阿里图床：...cib.jpg_b.jpg（尺寸变体）与 ...cib.jpg_.webp（格式变体），去掉变体即原图
_ALI1688_SIZE = re.compile(r"(\.(?:jpe?g|png|webp))[_.][a-z0-9]*\.(?:jpe?g|png|webp)$", re.I)
_SUNING_SIZE = re.compile(r"_\d+w_\d+h_[0-9a-z]+$", re.I)     # 苏宁图床：xxx.png_800w_800h_4e
# 唯品会图床：_420x420_90.jpg 尺寸后缀 + !85.webp 格式尾巴，去掉取回原图
_VIP_SIZE = re.compile(r"_\d+x\d+_\d+(\.(?:jpe?g|png|webp))(![\w.]+)?$", re.I)
# 沃尔玛图床：?odnHeight=117&odnWidth=117&odnBg=FFFFFF 是尺寸/背景参数，去掉 query 即原图
_WALMART_SIZE = re.compile(r"\?odn[^\"'\s]*", re.I)
# Temu 图床：?imageView2/2/w/150/q/50/format/avif 是缩放参数，去掉 query 即原图
_TEMU_SIZE = re.compile(r"\?imageView2[^\"'\s]*", re.I)
# Etsy 图床：il_75x75 / il_340x270 / il_794xN / il_1588xN 等尺寸变体，统一换 il_fullxfull 原图
# （高度位可能是字面 N，如 il_1588xN，故高度位匹配 N 或数字）
_ETSY_SIZE = re.compile(r"il_\d+x(?:N|\d+)(?=\.)", re.I)
# AliExpress 图床：可选 _NxM 尺寸后缀（多数主图/详情图本就是原图，无后缀）
_ALIEXPRESS_SIZE = re.compile(r"_\d+x\d+(?=\.(?:png|jpe?g|webp))", re.I)
# Lazada 图床：...jpg_720x720q80.jpg_.webp（尺寸 q 压缩 + 格式变体），去掉尾部变体即原图
_LAZADA_SIZE = re.compile(r"_\d+x\d+(?:q\d+)?\.(?:jpe?g|png|webp)(?:_?\.?webp)?$", re.I)
# Coupang 图床：/thumbnails/remote/<尺寸段>/image/...，去掉尺寸段即原图
_COUPANG_SIZE = re.compile(r"(/thumbnails/remote/)[^/]+/", re.I)
# Flipkart 图床：rukminim2.flixcart.com/image/<宽>/<高>/...（尺寸在路径段），rukmini1/rukminim2 同源不同域
_FLIPKART_HOST = re.compile(r"rukmini[a-z0-9]*\.flixcart\.com", re.I)
_FLIPKART_SIZE = re.compile(r"(/image/)\d+/\d+/", re.I)
# Allegro 图床：a.allegroimg.com/<s192|s400|...>/...，/original/ 即原图
_ALLEGRO_SIZE = re.compile(r"(a\.allegroimg\.com/)(?:s\d+(?:x\d+)?)/", re.I)
# MercadoLibre 图床：前缀 D_Q_NP / D_NQ_NP_2X 归一到 D_NQ_NP_，后缀单字母变体（-F/-V/-C/-R…）归一到 -O（原图）
_ML_PREFIX = re.compile(r"D_[A-Z]*_NP_(?:\d+X_)?", re.I)
_ML_SUFFIX = re.compile(r"-[A-Z](?=\.(?:webp|jpe?g|png)$)", re.I)
# Zalando 图床：?imwidth=N 控尺寸，统一取 imwidth=1800 大图
_ZALANDO_SIZE = re.compile(r"([?&])imwidth=\d+", re.I)
# Ozon 图床：ir.ozone.ru/s3/multimedia-<id>/<wc100|wc1000|c600|...>/<file>，去掉尺寸段即原图
_OZON_SIZE = re.compile(r"(ir\.ozone\.ru/s3/multimedia[^/]*/)(?:wc\d+|c\d+)/", re.I)
# Wildberries 图床：.../images/<c<宽>x<高>|big>/<N>.webp，缩略图换 /images/big/ 原图
_WB_SIZE = re.compile(r"(/images/)(?:c\d+x\d+|card\d+x\d+)/", re.I)
# 部分图床 URL 不带文件扩展名（Allegro a.allegroimg.com/original/<hash>/<slug>）：按域名放行，否则被后缀校验丢弃
_IMG_EXT_OPTIONAL = re.compile(r"allegroimg\.com/", re.I)

# JSON-LD / itemprop 里的价格常只给数字 + 币种代码：映射成展示符号
_CURRENCY_SYMBOL = {
    "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥", "CNY": "¥", "RMB": "¥",
    "KRW": "₩", "MYR": "RM", "SGD": "S$", "HKD": "HK$", "TWD": "NT$",
    "THB": "฿", "IDR": "Rp", "PHP": "₱", "VND": "₫", "INR": "₹", "AUD": "A$", "CAD": "C$",
    "PLN": "zł", "MXN": "MX$", "BRL": "R$", "TRY": "₺", "SEK": "kr", "DKK": "kr", "NOK": "kr",
    "RUB": "₽",
}

# 元素 style 里的背景图（京东画廊/详情图是 background-image，没有 <img>）
_BG_URL = re.compile(r"url\(\s*['\"]?([^)'\"\s]+)")

# 商品图集输出上限：商品图/图文详情图优先在前，够用即可（下游 OCR 前还会按尺寸预筛）
_IMAGE_LIMIT = 40


def _image_key(url: str) -> str:
    """图片 URL 唯一键：去 query/fragment，并折叠各平台尺寸标记。"""
    clean = url.split("?")[0].split("#")[0]
    clean = _AMAZON_SIZE.sub(r".\1", clean)
    clean = _EBAY_SIZE.sub("s-l", clean)
    clean = _SHOPEE_SIZE.sub("", clean)
    clean = _TB_SIZE.sub("", clean)
    clean = _ALI1688_SIZE.sub(r"\1", clean)
    clean = _SUNING_SIZE.sub("", clean)
    clean = _ETSY_SIZE.sub("il_SIZE", clean)
    clean = _LAZADA_SIZE.sub("", clean)
    clean = _COUPANG_SIZE.sub(r"\1", clean)
    # Flipkart：藏掉同源域名差异与 /image/<宽>/<高>/ 尺寸段，同图不同分辨率折叠成一个键
    clean = _FLIPKART_HOST.sub("rukmini.flixcart.com", clean)
    clean = _FLIPKART_SIZE.sub(r"\g<1>SIZE/SIZE/", clean)
    # Allegro /original/、MercadoLibre -O 都是原图形态，作为折叠后的唯一键
    clean = _ALLEGRO_SIZE.sub(r"\1original/", clean)
    clean = _ML_SUFFIX.sub("-O", _ML_PREFIX.sub("D_NQ_NP_", clean))
    clean = _ZALANDO_SIZE.sub(r"\1imwidth=SIZE", clean)
    # Ozon /images 尺寸段去掉（json-ld 原图与画廊 wc100 折叠成一键）；Wildberries 缩略图折叠到 /images/big/
    clean = _OZON_SIZE.sub(r"\1", clean)
    clean = _WB_SIZE.sub(r"\g<1>big/", clean)
    return clean


def _img_size(url: str) -> int:
    """从尺寸标记估计图的最长边像素（eBay s-l1600 / Shopee resize_w797 / 阿里 1200x1200 /
    阿里 -tps-172-108 / 阿里徽章 -105-24.png），无标记为 0。"""
    m = (
        re.search(r"s-l(\d{2,4})(?=\.)", url, re.I)
        or re.search(r"@resize_w(\d+)", url, re.I)
        or re.search(r"_(\d{2,4})x(\d{2,4})[^/]*$", url)
        or re.search(r"-tps-(\d{1,5})-(\d{1,5})", url)
        or re.search(r"-(\d{2,4})-(\d{2,4})\.(?:png|jpe?g|webp)", url, re.I)
        or re.search(r"/image/(\d{2,5})/(\d{2,5})/", url)   # Flipkart：/image/<宽>/<高>/
        or re.search(r"imwidth=(\d{2,5})", url, re.I)       # Zalando：?imwidth=N
    )
    if not m:
        return 0
    if m.lastindex and m.lastindex >= 2 and m.group(2):
        return max(int(m.group(1)), int(m.group(2)))
    return int(m.group(1))

def _upscale_image_url(url: str, platform: str) -> str:
    """把缩略图 URL 改写为原图：各平台图床按尺寸标记出图，去掉/替换标记即得原图。

    实测：Shopee @resize_w164 去后缀 2.5KB→33KB；阿里 _NxM 后缀去掉得原图；
    京东 !cc_350x350 处理后缀去掉得原图；eBay s-l140/500 统一升到 s-l1600。
    画廊小图（Shopee 多色 SKU 图等）升级为可用原图，不再因尺寸下限被丢弃。
    """
    clean = url.split("#")[0]
    if platform == "ebay":
        return _EBAY_SIZE.sub("s-l1600", clean)
    if platform == "shopee":
        return _SHOPEE_SIZE.sub("", clean)
    if platform in ("taobao", "tmall"):
        return _TB_SIZE.sub("", clean)
    if platform == "1688":
        # 阿里图床：.jpg_b.jpg（尺寸变体）/ .jpg_.webp（格式变体），去变体即原图
        return _ALI1688_SIZE.sub(r"\1", clean)
    if platform == "suning":
        # 苏宁图床：xxx.png_800w_800h_4e，去尺寸后缀得原图
        return _SUNING_SIZE.sub("", clean)
    if platform == "vip":
        # 唯品会图床：_420x420_90 / _750x8000_85 尺寸后缀与 !85.webp 格式尾巴，去掉取原图
        return _VIP_SIZE.sub(r"\1", clean)
    if platform == "jd":
        # 京东图床：路径段 /nX/ 是预设尺寸（n0 最大，n1=350 n2=160 n5=50 n9=25），
        # 统一换回 n0 取大图；sWxH_jfs 是缩放前缀，去掉即原图；
        # 文件名后的 !cr_/!cc_/!q/!c 是裁剪降质参数，去掉取回原始图。
        clean = re.sub(r"/n\d+/", "/n0/", clean)
        clean = re.sub(r"s\d+x\d+_jfs", "jfs", clean)
        return re.sub(r"![^/]*$", "", clean)  # 京东文件名不含 !，! 后必是处理后缀
    if platform == "walmart":
        # 沃尔玛图床：?odnHeight/odnWidth/odnBg 是缩放参数，去掉 query 即原图
        return _WALMART_SIZE.sub("", clean)
    if platform == "temu":
        # Temu 图床：?imageView2/2/w/N/q/M/format/avif 是缩放参数，去掉 query 即原图
        return _TEMU_SIZE.sub("", clean)
    if platform == "etsy":
        # Etsy 图床：il_300x300 / il_794xN / il_1588xN 等尺寸变体，统一换 il_fullxfull 原图
        return _ETSY_SIZE.sub("il_fullxfull", clean)
    if platform == "aliexpress":
        # AliExpress 图床：可选 _NxM 尺寸后缀，去掉取回原图
        return _ALIEXPRESS_SIZE.sub("", clean)
    if platform == "lazada":
        # Lazada 图床：...jpg_720x720q80.jpg_.webp 尺寸/格式变体，去掉尾部变体取原图
        return _LAZADA_SIZE.sub("", clean)
    if platform == "coupang":
        # Coupang 图床：/thumbnails/remote/<尺寸段>/image/...，去掉尺寸段取原图
        return _COUPANG_SIZE.sub(r"\1", clean)
    if platform in ("mercari", "rakuten"):
        # Mercari(mercdn) ?timestamp / 乐天(r10s) ?_ex=WxH 都是缓存/尺寸参数，去掉 query 即原图
        return clean.split("?")[0]
    if platform == "flipkart":
        # rukmini1/rukminim2 /image/<宽>/<高>/... → /image/1500/1500/ 取大图
        return _FLIPKART_SIZE.sub(r"\g<1>1500/1500/", clean)
    if platform == "allegro":
        # a.allegroimg.com/<s192|s400|...>/... → /original/ 取原图
        return _ALLEGRO_SIZE.sub(r"\1original/", clean)
    if platform == "mercadolibre":
        # D_NQ_NP_2X_<id>-F.webp → D_NQ_NP_<id>-O.webp 取原图
        return _ML_SUFFIX.sub("-O", _ML_PREFIX.sub("D_NQ_NP_", clean))
    if platform == "zalando":
        # img01.ztat.net ?imwidth=N → imwidth=1800 取大图
        return _ZALANDO_SIZE.sub(r"\1imwidth=1800", clean)
    if platform == "otto":
        # i.otto.de 图床 ?$formatz$ 是尺寸/格式预设，去掉 query 取原图
        return clean.split("?")[0]
    if platform == "ozon":
        # ir.ozone.ru/s3/multimedia-<id>/<wc100|wc600|wc1000|c600>/<file> → 去尺寸段取原图
        return _OZON_SIZE.sub(r"\1", clean)
    if platform == "wildberries":
        # .../images/c246x328/<N>.webp → /images/big/<N>.webp 取大图（query picsUpdate 保留）
        return _WB_SIZE.sub(r"\g<1>big/", clean)
    return url


_BOILER_SENT = [p.lower() for p in _CHROME_PHRASES]

# 各平台 <title>/og:title 的站点后缀与营销尾巴（"-淘宝网"、"| eBay"、"【行情 报价 价格 评测】-京东"、
# "- 阿里巴巴"、"【价格 图片 品牌 报价】-苏宁易购xx旗舰店"、"- Temu Brazil"、" - Etsy Hong Kong"、
# "| Lazada Malaysia"、"- メルカリ"、"| 쿠팡" 等；乐天是「【楽天市場】商品名：店舗名」的全角冒号形式）
_TITLE_TRASH = re.compile(
    r"(?:(?:\s*【[^】]*】)*\s*[-—–_|｜]\s*(淘宝网|tmall\.com\s*天猫|天猫|京东商城?|京东|阿里巴巴|苏宁易购[^|｜]*|唯品会[^|｜]*"
    r"|eBay|Shopee[^|｜]*|Temu[^|｜]*|Walmart\.com|AliExpress[^|｜]*|Etsy[^|｜]*"
    r"|Lazada[^|｜]*|メルカリ|쿠팡|Zalando[^|｜]*|Allegro|Flipkart[^|｜]*|Mercado\s*Libre[^|｜]*|Meses sin interés)"
    r"|：\s*[^：]{1,40}"
    r"|\s*•\s*Cena\s*•\s*Opinie(?:\s*[-—–]\s*[^•]+)?"
    r"|\s*Price in India\s*[-—–]\s*Buy.*?online at Flipkart\.com"
    r"|\s*купить\s+[cс]\s+доставкой.*"       # Ozon：「… купить c доставкой на OZON по низкой цене (sku)」
    r"|\s*купить\s+за\s+.*)$",                # Wildberries：「… купить за 2 877 ₽ в интернет‑магазине Wildberries」
    re.I,
)

# 站点名前缀（乐天：标题以「【楽天市場】」开头）
_TITLE_LEAD = re.compile(r"^\s*【楽天市場】\s*")


def _clean_title(text: str) -> str:
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    return _TITLE_TRASH.sub("", _TITLE_LEAD.sub("", t)).strip()


# 价格文本 → 展示价。三种写法都要认：
#   ① 符号前缀（可带字母前缀）：HK$8.72 / R$35,81 / ¥3,700
#   ② 币种代码前缀：RM 57.90 / Rp 1.250.000（Lazada/Shopee 把 RM 与数值拆成两个节点）
#   ③ 数值 + 后置单位：49,973 円（乐天）/ 134,410원（酷澎）
_PRICE_CODES = r"RM|Rp|NT\$|HK\$|S\$|US\$|R\$|zł|KRW|JPY|CNY|RMB|USD|EUR|GBP|MYR|SGD|THB|IDR|PHP|VND|TWD|AUD|CAD|INR|PLN|MXN|BRL|SEK|DKK|NOK|TRY|RUB"
_PRICE_RE = re.compile(
    r"([A-Za-z]{0,3})?([$€£¥￥₩₹฿₽])\s?([\d,]+(?:\.\d{1,2})?)"  # ① 符号前缀
    r"|\b(" + _PRICE_CODES + r")\.?\s*([\d,]+(?:\.\d{1,2})?)"    # ② 币种代码前缀
    r"|([\d,]+(?:\.\d{1,2})?)\s*(円|원)",                        # ③ 数值 + 后置单位
    re.I,
)
# 后置单位 → 展示符号（日元/韩元）
_PRICE_UNIT_SYMBOL = {"円": "¥", "원": "₩"}


def _clean_price(text: str) -> str:
    m = _PRICE_RE.search(str(text or ""))
    if not m:
        return ""
    g = m.groups()
    if g[1] is not None:  # ① 符号前缀
        return f"{g[0] or ''}{g[1]}{g[2]}"
    if g[3] is not None:  # ② 币种代码前缀
        return f"{g[3].upper()} {g[4]}"
    return f"{_PRICE_UNIT_SYMBOL.get(g[6], '')}{g[5]}"  # ③ 数值 + 后置单位


def _has_currency_marker(price: str) -> bool:
    """价格串是否已带币种标记（符号 / 币种代码 / 后置单位 zł），避免重复补符号。"""
    if re.search(r"[$€£¥￥₩₹฿₽]", price):
        return True
    if re.search(r"zł\b", price, re.I):
        return True
    return bool(re.match(r"^\s*[A-Za-z]{2,3}\b", price))


def _format_amount(raw: str, code: str) -> str:
    """JSON-LD / <meta itemprop> 只给数字（+币种代码）时拼出展示价。"""
    raw = str(raw or "").strip()
    if not raw:
        return ""
    hit = _clean_price(raw)  # raw 自带符号/单位（部分站点 itemprop="price" 已带 ¥）
    if hit:
        return hit
    sym = _CURRENCY_SYMBOL.get(str(code or "").upper(), "")
    if sym:
        return f"{sym}{raw}"
    return f"{code} {raw}" if code else raw


def _join_groups(m: "re.Match[str]") -> str:
    """把正则的多个捕获组按序拼接（Mercari 价格把 ¥ 与数值拆成两个 span）。"""
    return "".join(g for g in m.groups() if g)


def _profile_for(url: str) -> dict | None:
    host = (urlparse(url).hostname or "").lower()
    for profile in PLATFORM_PROFILES:
        if any(h in host for h in profile["hosts"]):
            return profile
    return None


# 画像名 → 对外展示的平台名（报告/审查用；与 UI PLATFORMS、config.PLATFORM_DOMAINS 一致）
_PROFILE_DISPLAY = {
    "amazon": "Amazon", "ebay": "eBay", "shopee": "Shopee", "lazada": "Lazada",
    "rakuten": "Rakuten", "mercari": "Mercari", "coupang": "Coupang", "temu": "Temu",
    "aliexpress": "AliExpress", "etsy": "Etsy", "walmart": "Walmart", "shopify": "Shopify",
    "flipkart": "Flipkart", "allegro": "Allegro", "mercadolibre": "MercadoLibre",
    "otto": "OTTO", "zalando": "Zalando", "ozon": "Ozon", "wildberries": "Wildberries",
    "jd": "JD", "taobao": "Taobao", "tmall": "Tmall", "1688": "1688",
    "suning": "Suning", "vip": "VIP",
}


def platform_name_for(url: str) -> str | None:
    """按 URL 推断平台展示名（命中画像才有值，否则 None）。"""
    profile = _profile_for(url)
    if not profile:
        return None
    return _PROFILE_DISPLAY.get(profile["name"], profile["name"].title())


def _filter_chrome(text: str) -> str:
    """剔除网页模板噪声句与代码句（整句判定才删），并剥离平台自身推广/导流文案。"""
    if not text:
        return ""
    sentences = re.split(r"(?<=[。.!?？！])\s+|\n+", text)
    kept = []
    for s in sentences:
        s = s.strip()
        if not s:
            continue
        if any(p in s.lower() for p in _BOILER_SENT) or _looks_like_code(s):
            continue
        # 平台广告（"扫一扫 下载苏宁易购APP 关注苏宁推客公众号 自购省钱·分享赚钱"）：
        # 片段命中即剥离；剥离后仅剩零碎词（<6 字）则整句丢弃，避免平台的锅算到商品头上
        if _PLATFORM_AD_RE.search(s):
            s = re.sub(r"\s+", " ", _PLATFORM_AD_RE.sub(" ", s)).strip()
            if len(s) < 6:
                continue
        kept.append(s)
    return " ".join(kept)


def validate_url(url: str) -> str:
    """校验并规范化 URL；不合法抛 FetchError。允许无点主机名（localhost / Docker 服务名）。

    注意：这里只做输入规范化；真正的出站安全校验（SSRF）在 fetch_page /
    download_image 中由 ssrf 模块执行，私网/回环地址默认会被拦截。
    """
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
    """抓取页面 HTML（经 SSRF 校验：协议白名单 + DNS/IP 检查 + 逐跳重定向校验）。"""
    from . import ssrf

    try:
        return ssrf.fetch_text_checked(url, timeout=timeout)
    except ssrf.SSRFError as exc:
        raise FetchError(f"Blocked: {exc}") from exc


def download_image(url: str, timeout: float = HTTP_TIMEOUT) -> bytes | None:
    """下载图片字节（经 SSRF 校验）；失败返回 None（单图失败不中断流水线）。"""
    from . import ssrf

    if _IMAGE_DENY.search(url):
        return None
    try:
        content = ssrf.fetch_bytes_checked(url, timeout=timeout)
        if len(content) > 2048:  # 小于 2KB 多为图标/占位图
            return content
    except (httpx.HTTPError, ssrf.SSRFError, FetchError):
        # ssrf 内部会把 httpx 网络错误/HTTP 4xx 归一为 FetchError；
        # 这里必须一并吞掉，否则单张图片下载失败会中断整个扫描（Image extraction failed）。
        return None
    except (ValueError, TypeError):
        # 非法/畸形图片 URL 同样只跳过该图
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
        self.itemprop: dict[str, list[str]] = {}  # <meta itemprop="..."> 内容（乐天商品图/价格用）
        self.json_ld: list[dict] = []
        self.h1: list[str] = []
        self.list_items: list[str] = []
        self.images: list[str] = []
        self.image_hints: list[bool] = []  # 与 images 平行：该图是否落在商品图/图文详情区域
        self._image_keys: dict[str, int] = {}  # 折叠键 → images 下标（同图取最大分辨率）
        self.text_parts: list[str] = []
        # 平台桶
        self.buckets: dict[str, list[str]] = {"title": [], "price": [], "bullets": [], "desc": [], "brand": [], "seller": [], "page": []}
        self._stack: list[tuple[str, str, str, bool]] = []  # (tag, id, classes, opened_content_region)
        self._capture: str | None = None
        self._buf: list[str] = []
        self._json_buf: list[str] | None = None
        self._skip_depth = 0  # script/style 等非文本标签深度
        self._content_depth = 0
        self.seen_content_region = False
        self._pairs: list[list] = []  # 打开中的参数对容器：[入栈位置, 文本缓冲]
        self._cur_el: tuple[str, str] = ("", "")  # 当前处理标签的 (id, class)，供 img 等 void 元素自查
        self._primary_now = False  # 当前标签是否位于商品图/图文详情区域

    # ---------------- 匹配辅助 ----------------

    def _any_stack(self, ids_key: str = "", classes_key: str = "") -> bool:
        ids = set(self.profile.get(ids_key, [])) if ids_key else set()
        classes = set(self.profile.get(classes_key, [])) if classes_key else set()
        # 哈希类名（CSS Module，如 MainTitle--PiA4nmJz）按前缀匹配：xxx_classes 附带 xxx_class_prefixes
        prefixes = tuple(self.profile.get(classes_key.replace("_classes", "_class_prefixes"), [])) if classes_key else ()
        for _tag, eid, ecls, _ in self._stack:
            if eid and eid in ids:
                return True
            if ecls:
                tokens = ecls.split()
                if any(c in tokens for c in classes):
                    return True
                if prefixes and any(t.startswith(p) for t in tokens for p in prefixes):
                    return True
        return False

    def _in_region(self, ids_key: str = "", classes_key: str = "") -> bool:
        return self._any_stack(ids_key, classes_key)

    def _match_primary(self, eid: str, ecls: str) -> bool:
        """当前标签是否位于商品图/图文详情区域（画像 primary_image_*）。

        这些区域里的图是商品主图/图文详情图，输出时优先，避免被页面装饰图挤掉。
        同时检查当前元素本身（img 是 void 元素，不入栈，须自查）。
        """
        ids = set(self.profile.get("primary_image_ids", []))
        prefixes = tuple(self.profile.get("primary_image_class_prefixes", []))
        if not ids and not prefixes:
            return False
        candidates = [(eid, ecls)] + [(sid, scls) for _t, sid, scls, _ in self._stack]
        for cid, ccls in candidates:
            if cid and cid in ids:
                return True
            if ccls and prefixes and any(t.startswith(p) for t in ccls.split() for p in prefixes):
                return True
        return False

    # ---------------- 参数对（label：value）抓取 ----------------
    # 无"五点说明"的平台（京东/淘宝/天猫/eBay item specifics）用逐项容器拼成参数对兜底

    def _is_pair_item(self, eid: str, ecls: str) -> bool:
        if ecls:
            tokens = ecls.split()
            # 排除项：eBay 价格优惠明细等复用 ux-labels-values 的非参数容器
            excludes = self.profile.get("pair_item_exclude_class_prefixes", [])
            if any(t.startswith(p) for t in tokens for p in excludes):
                return False
            if any(c in tokens for c in self.profile.get("pair_item_classes", [])):
                return True
            prefixes = self.profile.get("pair_item_class_prefixes", [])
            if any(t.startswith(p) for t in tokens for p in prefixes):
                return True
        elif eid and eid in set(self.profile.get("pair_item_ids", [])):
            return True
        return False

    def _pair_swap_for(self, eid: str, ecls: str) -> bool:
        """该参数项是否是「值在前、标签在后」的 DOM（京东参数区、淘宝/天猫重点参数）。"""
        if self.profile.get("pair_swap"):
            return True
        if ecls:
            tokens = ecls.split()
            prefixes = self.profile.get("pair_item_swap_class_prefixes", [])
            if any(t.startswith(p) for t in tokens for p in prefixes):
                return True
        eid_prefixes = self.profile.get("pair_item_swap_ids", [])
        return bool(eid and eid in eid_prefixes)

    def _in_pair_scope(self) -> bool:
        """配置了 pair_within_* 时只在该区域内认参数项，否则全页有效。"""
        if not any(k in self.profile for k in ("pair_within_ids", "pair_within_classes", "pair_within_class_prefixes")):
            return True
        return self._any_stack("pair_within_ids", "pair_within_classes")

    def _emit_pair(self, buf: list[str], swap: bool):
        segs = []
        for s in buf:
            if s and (not segs or segs[-1] != s):
                segs.append(s)
        if not segs:
            return
        if self.profile.get("pair_first_two") and len(segs) > 2:
            segs = segs[:2]  # eBay 值里带 infotip 气泡长文本，只取标签+值
        if swap:  # 值在前、标签在后的 DOM：换回「标签：值」
            segs = [segs[-1], *segs[:-1]] if len(segs) >= 2 else segs
        text = f"{segs[0]}：{' '.join(segs[1:])}" if len(segs) >= 2 else segs[0]
        text = text.strip()
        if 6 <= len(text) <= 300:
            self.buckets["bullets"].append(text)

    # ---------------- 标签事件 ----------------

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        attr = {k.lower(): (v or "") for k, v in attrs}
        eid = attr.get("id", "")
        ecls = attr.get("class", "")
        # 当前标签上下文：供 img（void，不入栈）自查区域归属与排除规则
        self._cur_el = (eid, ecls)
        self._primary_now = self._match_primary(eid, ecls)

        # JSON-LD 单独捕获（不入 skip，不进文本流）
        if tag == "script" and attr.get("type", "").lower() == "application/ld+json":
            self._json_buf = []
            self._stack.append((tag, eid, ecls, False))
            return
        # 脚本/样式/模板等：内容不是文案，整体跳过
        if tag in _SKIP_TAGS or tag == "script":
            self._skip_depth += 1
            self._stack.append((tag, eid, ecls, False))
            return

        opened = False
        content_ids = set(self.profile.get("content_ids", []))
        content_classes = set(self.profile.get("content_classes", []))
        content_prefixes = tuple(self.profile.get("content_class_prefixes", []))
        if eid and eid in content_ids:
            opened = True
        elif ecls and (content_classes or content_prefixes):
            tokens = ecls.split()
            if any(t in content_classes for t in tokens) or any(t.startswith(p) for t in tokens for p in content_prefixes):
                opened = True
        if opened:
            self._content_depth += 1
            self.seen_content_region = True
        if tag not in _VOID_TAGS:  # void 元素无闭合标签，入栈会错位
            self._stack.append((tag, eid, ecls, opened))
            # 参数项容器开抓（京东/淘宝/天猫/eBay item specifics）
            if self._is_pair_item(eid, ecls) and self._in_pair_scope():
                self._pairs.append([len(self._stack), [], self._pair_swap_for(eid, ecls)])

        if tag == "meta":
            key = (attr.get("property") or attr.get("name") or "").lower()
            if key and attr.get("content"):
                self.meta[key] = attr["content"]
            # <meta itemprop="...">（无 property/name 键）：乐天把商品图/价格放在这里
            itemprop = (attr.get("itemprop") or "").lower()
            if itemprop and attr.get("content"):
                self.itemprop.setdefault(itemprop, []).append(attr["content"])
        elif tag in ("h1", "title", "li"):
            self._capture = tag
            self._buf = []
        elif tag == "img":
            self._handle_img(attr)
        elif tag == "link" and attr.get("imagesrcset") and not self._skip_dom_images():
            self._push_srcset(attr["imagesrcset"])  # Shopee 主图在 <link rel=preload imagesrcset>
        elif tag == "source" and attr.get("srcset") and not self._skip_dom_images():
            self._push_srcset(attr["srcset"])  # <picture><source srcset>
        # 京东等平台的画廊/详情图是元素背景图，不在 <img> 里
        style = attr.get("style", "")
        if "url(" in style and not self._skip_dom_images():
            for u in _BG_URL.findall(style):
                self._push_image(urljoin(self.base_url, u))

    def _skip_dom_images(self) -> bool:
        """画像声明 image_skip_dom：DOM 里塞满推荐位商品图（Flipkart/Allegro/OTTO/Zalando），
        图片只从 JSON-LD / 内嵌 JSON 图集取，避免把推荐位商品图当成本商品图。"""
        return bool(self.profile.get("image_skip_dom"))

    def _handle_img(self, attr: dict[str, str]):
        # 画像声明的直链图属性（MercadoLibre 画廊 figure 的 data-zoom）：始终收集
        for attr_name in self.profile.get("image_attr_urls", []):
            val = attr.get(attr_name)
            if val:
                self._push_image(urljoin(self.base_url, val.split(" ")[0]))
        if self._skip_dom_images():
            return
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
        # eBay 高清原图在 data-zoom-src；部分站点真图在 srcset（src 只是占位图）
        if attr.get("data-zoom-src"):
            self._push_image(attr["data-zoom-src"])
        if attr.get("srcset"):
            self._push_srcset(attr["srcset"])
        # 懒加载真图：src 是占位符（s.gif / 1×1）或缺失时，真图在这些属性里。
        # data-original（唯品会主图/详情图）、src-large / src-medium（苏宁主图，src 只是本地占位）、
        # data-src / data-ks-lazyload（淘宝天猫图文详情）/ data-lazyload（京东图文详情 imgzone 图）
        for lazy_attr in ("data-original", "src-large", "src-medium", "data-src", "data-ks-lazyload", "data-lazyload"):
            if attr.get(lazy_attr):
                self._push_image(urljoin(self.base_url, attr[lazy_attr]))
        src = attr.get("src") or ""
        if src:
            self._push_image(urljoin(self.base_url, src))

    def _image_excluded(self) -> bool:
        """当前元素是否在评论/店铺装修/推荐位等非商品图区域（画像 image_exclude_class_prefixes / _ids）。

        img 是 void 元素不入栈，故当前元素的 class/id 也纳入判定（top-shop-icon 等）。
        """
        prefixes = self.profile.get("image_exclude_class_prefixes", [])
        ids = set(self.profile.get("image_exclude_ids", []))
        if not prefixes and not ids:
            return False
        cur_id, cur_cls = self._cur_el
        if cur_id and cur_id in ids:
            return True
        for eid in [cur_id] + [i for _t, i, _c, _ in self._stack]:
            if eid and eid in ids:
                return True
        for ecls in ([cur_cls] if cur_cls else []) + [cls for _t, _i, cls, _ in self._stack]:
            if ecls and prefixes and any(t.startswith(p) for t in ecls.split() for p in prefixes):
                return True
        return False

    def _push_image(self, url: str):
        if url.startswith("data:") or _IMAGE_DENY.search(url):
            return
        # 画像声明 image_only_primary：只收商品图区域（ozon 幻灯 pdp_x8 / wildberries 主图 miniatureSlide）
        # 的图，页面其余位置塞满"相似商品"推荐位商品图，混进来会 OCR 出无关商品
        if self.profile.get("image_only_primary") and not self._primary_now:
            return
        if self._image_excluded():
            return  # 顾客评论图、店铺 logo 等不进商品图集
        # 缩略图先升级为原图（尺寸标记改写），同图的不同分辨率自然折叠成一个键
        url = _upscale_image_url(url, (self.profile or {}).get("name", ""))
        # 京东/阿里图床常给 .jpg.avif 双后缀：去掉 avif/heic 尾巴取回原始格式（可下载可 OCR）
        url = re.sub(r"\.(avif|heic)$", "", url, flags=re.I)
        # 京东图床后缀形如 .jpg!cc_350x350，! 前即为真实扩展名；
        # Allegro 等图床 URL 不带扩展名，按域名放行
        if not re.search(r"\.(png|jpe?g|webp)(\?|!|$)", url, re.I) and not _IMG_EXT_OPTIONAL.search(url):
            return
        key = _image_key(url)
        size = _img_size(url)
        if 0 < size < 300:
            return  # 未知平台缩略图兜底剔除（已知平台已在上面升级为原图）
        if key in self._image_keys:
            idx = self._image_keys[key]
            if size > _img_size(self.images[idx]):
                self.images[idx] = url  # 同图不同分辨率：原位换成最大那张
            if self._primary_now:
                self.image_hints[idx] = True  # 同图出现于商品图区域即标为商品图
            return
        self._image_keys[key] = len(self.images)
        self.images.append(url)
        self.image_hints.append(self._primary_now)

    def _push_srcset(self, srcset: str):
        """srcset 按升序列多分辨率：倒序取，尺寸折叠后只留最大那张。"""
        for part in reversed(srcset.split(",")):
            url = part.strip().split(" ")[0]
            if url:
                self._push_image(urljoin(self.base_url, url))

    def handle_endtag(self, tag: str):
        if self._stack:
            ptag, _id, _cls, opened = self._stack.pop()
            if opened:
                self._content_depth = max(0, self._content_depth - 1)
            if ptag in _SKIP_TAGS or (ptag == "script" and self._json_buf is None):
                self._skip_depth = max(0, self._skip_depth - 1)
        # 参数项容器闭合：拼成「标签：值」进五点桶
        while self._pairs and self._pairs[-1][0] > len(self._stack):
            _pos, buf, swap = self._pairs.pop()
            self._emit_pair(buf, swap)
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

    def _in_chrome_element(self) -> bool:
        """当前文本是否位于链接/按钮等交互元素内（此类文本是 chrome，不是商品文案）。"""
        return any(t in _CHROME_TAGS for t, _, _, _ in self._stack)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]):
        """自闭合标签 <tag/>：只有真正入栈的标签才补 endtag，保持栈平衡。"""
        before = len(self._stack)
        self.handle_starttag(tag, attrs)
        if len(self._stack) > before:
            self.handle_endtag(tag)

    def handle_data(self, data: str):
        if self._json_buf is not None:
            self._json_buf.append(data)
            return
        if self._skip_depth > 0:
            return  # script/style/template 内容一律不是文案
        if self._capture:
            self._buf.append(data)
        text = re.sub(r"\s+", " ", data).strip()
        if self._pairs and text and not _looks_like_code(text):
            for pair in self._pairs:  # 参数对值可能是链接（chrome），但在这里是数据
                pair[1].append(text)
        # 单字符价格符号（苏宁价格把 ¥ 放在独立 <i>¥</i> 里）保留，其余单字符是噪声
        if (len(text) < 2 and not re.fullmatch(r"[$€£¥￥]", text)) or _looks_like_code(text):
            return
        # 链接/按钮内的文本是页面 chrome（如"查看更多商品信息"跳转按钮），不进商品桶；
        # 但价格（唯品会价格放在加购按钮内）、品牌/卖家区域内的链接文字本身就是商品信息，放行
        if self._in_chrome_element():
            if self._any_stack("price_ids", "price_classes") and re.search(r"[$€£¥￥\d]", text):
                self.buckets["price"].append(text)
            elif self._any_stack("brand_ids", "brand_classes") and len(text) <= 120:
                self.buckets["brand"].append(text)
            elif self._any_stack("seller_ids", "seller_classes") and len(text) <= 160:
                self.buckets["seller"].append(text)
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
        elif self._any_stack("seller_ids", "seller_classes") and len(text) <= 160:
            self.buckets["seller"].append(text)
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
        # ProductGroup（Zalando 用 ProductGroup 承载商品名/品牌/图集）同样视为商品节点
        if any(str(x).lower() in ("product", "productgroup") for x in types):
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


_OFFICIAL_PAT = re.compile(r"official|旗舰|官方|自营", re.I)


def _parse_seller(raw: str) -> str:
    """从卖家区域文本提取卖家名：'Sold by X' / 'Visit the X Store' / '由X销售'。"""
    raw = re.sub(r"\s+", " ", raw).strip()
    for pat in (
        r"sold by\s+([\w\s&.'\-]+?)(?:\s+and\b|\s+ships|\s*$)",
        r"visit the\s+([\w\s&.'\-]+?)\s+store",
        r"由\s*([\w\s&.'\-一-鿿]+?)\s*(?:销售|发货|售卖)",
        r"([\w一-鿿&.'\-]{2,40}?(?:旗舰店|自营店|专卖店|专营店))",  # 京东/天猫店铺卡：xx旗舰店
        r"seller\s*[:：]\s*([\w\s&.'\-]+)",
    ):
        m = re.search(pat, raw, re.I)
        if m:
            return m.group(1).strip()[:80]
    # 无固定句式时（eBay 卖家卡等）取区域文本首部，避免漏掉纯店名
    return raw[:80] if re.search(r"[A-Za-z一-鿿]", raw) else ""


def _extract_seller(buckets_seller: list[str], buckets_brand: list[str]) -> tuple[str, bool]:
    """合并卖家/品牌区域文本，返回 (卖家名, 是否官方店)。

    卖家桶有内容时只用卖家桶：品牌桶的内容已单独抽成 brand，混进来会污染卖家名
    （Lazada「卖家=某店铺」+ 品牌链接文本拼接后重复）。卖家桶为空才回退品牌桶
    （「Visit the X Store」这类店铺信息常挂在品牌元素上）。
    """
    raw = " ".join(buckets_seller) if buckets_seller else " ".join(buckets_brand)
    combined = " ".join(buckets_seller + buckets_brand)
    if not raw.strip():
        return "", False
    seller = _parse_seller(raw)
    official = bool(_OFFICIAL_PAT.search(combined))
    return seller, official


# ---------------- 页面内嵌 JS 数据（Temu window.rawData / AliExpress imagePathList） ----------------
# 前端渲染或"网页另存"后，DOM 里可能取不到标题/价格/店铺/图集，改从内嵌 JSON 取。
# 画像 js_data 形如 {"title": "goodsName", "gallery": "gallery"}，值为 JS 对象里的键名。

def _json_unescape(raw: str) -> str:
    """还原 JSON 字符串字面量里的转义（如 Temu 图床 https:\\u002F\\u002Fimg...）。"""
    try:
        return json.loads(f'"{raw}"')
    except json.JSONDecodeError:
        return raw.replace("\\/", "/")


def _js_string(html: str, key: str) -> str:
    """取页面内嵌 JS 里 `"key": "值"` 的字符串值（首个匹配）。"""
    m = re.search(r'"%s"\s*:\s*"((?:[^"\\]|\\.)*)"' % re.escape(key), html)
    return _json_unescape(m.group(1)).strip() if m else ""


def _js_array_text(html: str, key: str) -> str:
    """截取页面内嵌 JS 里 `"key": [ ... ]` 的数组原文（按括号配平，跳过字符串内的括号）。"""
    m = re.search(r'"%s"\s*:\s*\[' % re.escape(key), html)
    if not m:
        return ""
    start = m.end() - 1
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(html)):
        c = html[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
            if depth == 0:
                return html[start:i + 1]
    return ""


def _js_gallery(html: str, key: str) -> list[str]:
    """取内嵌 JS 里的图片数组：对象项取 "url"（Temu gallery），纯字符串项直接取（AliExpress imagePathList）。"""
    raw = _js_array_text(html, key)
    if not raw:
        return []
    urls: list[str] = []
    for m in re.finditer(r'"url"\s*:\s*"((?:[^"\\]|\\.)*)"', raw):
        urls.append(_json_unescape(m.group(1)))
    if not urls:  # imagePathList 是纯字符串数组，没有 "url" 键
        for m in re.finditer(r'"(https?:[^"]+)"', raw):
            urls.append(_json_unescape(m.group(1)))
    return [u for u in urls if re.search(r"\.(png|jpe?g|webp)(\?|$)", u, re.I) or _IMG_EXT_OPTIONAL.search(u)]


def extract_product(html: str, url: str) -> dict[str, Any]:
    """从 HTML 抽取商品信息：平台画像优先，JSON-LD/OG 补充，通用解析兜底。"""
    profile = _profile_for(url)
    parser = _ProductParser(url, profile)
    # eBay 等页面正文在 1.3MB+ 处（前几百 KB 是 CSS/JS），实测 eBay live outerHTML 约 3.16MB；
    # 截断预算要覆盖真实商品区并留有余量（入口上限 8MB）
    parser.feed(html[:6_000_000])
    b = parser.buckets

    # 亚马逊画廊补全：<img> 只能抓到主图（缩略图小尺寸被 _IMAGE_DENY 过滤），
    # 完整商品图集在页面 JS 的 "hiRes" 字段里，按陈列顺序补齐；
    # 仅当 hiRes 为空才回退 "large"（页面其它模块也带 "large"，避免串入无关商品图）
    if (profile or {}).get("name") == "amazon":
        parser._cur_el = ("", "")
        parser._primary_now = False
        gallery = _AMAZON_HIRES.findall(html) or _AMAZON_LARGE.findall(html)
        for u in gallery:
            parser._push_image(u)

    # 页面内嵌 JS 数据补全（Temu window.rawData / AliExpress imagePathList）：
    # DOM 取不到的标题/价格/店铺/图集改从内嵌 JSON 取；图集按商品主图处理（优先在前）
    js_data = (profile or {}).get("js_data") or {}
    js_seller = ""
    if js_data:
        if js_data.get("title") and not b["title"]:
            v = _js_string(html, js_data["title"])
            if v:
                b["title"].append(v)
        if js_data.get("price") and not b["price"]:
            v = _js_string(html, js_data["price"])
            if v:
                b["price"].append(v)
        if js_data.get("seller"):
            js_seller = _js_string(html, js_data["seller"])
            if js_seller and not b["seller"]:
                b["seller"].append(js_seller)
        if js_data.get("gallery"):
            parser._stack = []  # feed 已结束，清栈避免残留区域把图集排除掉
            parser._cur_el = ("", "")
            parser._primary_now = True
            for u in _js_gallery(html, js_data["gallery"]):
                parser._push_image(u)

    node = _first_product_node(parser.json_ld) or {}
    offers = node.get("offers") if isinstance(node.get("offers"), dict) else {}

    # 价格：平台桶 > 平台正则 > itemprop（乐天 <meta itemprop="price">）> JSON-LD > og meta
    price = ""
    if b["price"]:
        # 币种符号与数值常被拆成相邻文本节点（苏宁 <i>¥</i>5999.<span>00</span>），拼接后归并
        price = _clean_price(" ".join(b["price"])) or b["price"][0]
    # 平台专属正则优先于通用兜底（Walmart itemprop 锚点 / Mercari data-testid）
    field_patterns = (profile or {}).get("field_regex") or {}
    if not price and field_patterns.get("price"):
        m = re.search(field_patterns["price"], html, re.I)
        if m:
            # 正则命中的是原始 HTML 片段：先解实体（OTTO "74,43&nbsp;€"），并把不换行/窄空格归一成普通空格
            raw = unescape(_join_groups(m)).replace("\xa0", " ").replace("\u2009", " ").strip()
            price = _clean_price(raw) or raw
    if not price and parser.itemprop.get("price"):
        raw = parser.itemprop["price"][0].strip()
        code = (parser.itemprop.get("priceCurrency") or [""])[0].strip().upper()
        price = _format_amount(raw, code)
    if not price:
        # JSON-LD/og 兜底：保持既有展示（USD 用 $，其余 "CODE 数值"），不套用符号映射
        raw = str(offers.get("price") or parser.meta.get("og:price:amount") or "").strip()
        code = str(offers.get("priceCurrency") or parser.meta.get("og:price:currency") or "").upper()
        if raw:
            price = f"${raw}" if code == "USD" else (f"{code} {raw}" if code else raw)
    # 纯数字/无币种标记的价格按画像币种补符号（Lazada 57.90 → RM57.90；乐天 49,973 → ¥49,973）
    currency_symbol = (profile or {}).get("currency", "")
    if price and currency_symbol and not _has_currency_marker(price):
        price = f"{currency_symbol}{price}"
    if price and not re.search(r"[$€£¥￥]", price) and (profile or {}).get("name") in ("jd", "taobao", "tmall", "1688", "suning", "vip"):
        price = f"¥{price}"  # 国内平台币种符号常被拆进图标字体/独立 span，纯数字价格补 ¥

    # 京东/淘宝/天猫的 h1 是挂件或缺失，商品名以 <title> 为准；其余平台保持原优先级
    html_title = _clean_title(parser.title)
    name = (
        (b["title"][0] if b["title"] else "")
        or node.get("name")
        or parser.meta.get("og:title")
        or (html_title if (profile or {}).get("prefer_html_title") else "")
        or (parser.h1[0] if parser.h1 else "")
        or html_title
        or "Unknown product"
    )
    name = _clean_title(name)
    brand = ""
    if b["brand"]:
        brand = _parse_brand(" ".join(b["brand"]))
    if not brand:
        brand = node.get("brand", {}).get("name") if isinstance(node.get("brand"), dict) else (node.get("brand") or "")
    seller, official_store = _extract_seller(b["seller"], b["brand"])
    if not seller and js_seller:
        seller = js_seller[:80]  # 乐天店铺名在内嵌 JSON 的 shopName（DOM 无稳定店名节点）
        if _OFFICIAL_PAT.search(js_seller):
            official_store = True
    if not seller and (profile or {}).get("seller_url_regex"):
        # Shopee 等店铺名是哈希类名：从店铺链接 slug 提取（跳过类目链接）
        for m in re.finditer(profile["seller_url_regex"], html):
            slug = m.group(1)
            if "cat." not in slug and not slug.startswith(("search", "m.")):
                seller = slug[:80]
                break
    if not official_store and (profile or {}).get("official_marker"):
        official_store = profile["official_marker"] in html  # Shopee Mall 官方店徽章节点

    # 属性锚点正则取名（Walmart Atomic 设计系统无稳定类名：品牌/卖家/价格在 data-* 锚点文本里）
    for field, pattern in field_patterns.items():
        m = re.search(pattern, html, re.I)
        if not m:
            continue
        val = unescape(_join_groups(m)).strip()
        if field == "brand" and not brand:
            brand = _parse_brand(val)
        elif field == "seller" and not seller:
            seller = val[:80]
            if _OFFICIAL_PAT.search(val):
                official_store = True
        elif field == "price" and not price:
            price = _clean_price(val) or val

    description = " ".join(b["desc"]) if b["desc"] else (node.get("description") or parser.meta.get("og:description") or "")
    # 无五点说明的平台（Shopee/eBay 等）：描述里的 • 条目可拆成要点
    desc_parts = [p.strip() for p in re.split(r"[\n•]\s*", str(description or "")) if 6 <= len(p.strip()) <= 300]
    bullets = _dedup_keep_order(b["bullets"])[:8]
    if not bullets and (profile or {}).get("prefer_desc_bullets") and len(desc_parts) >= 2:
        bullets = _dedup_keep_order(desc_parts)[:8]
    if not bullets:
        bullets = _dedup_keep_order(parser.list_items)[:8]
    if not bullets and len(desc_parts) >= 2:
        bullets = _dedup_keep_order(desc_parts)[:8]
    if not brand:
        # 参数对兜底：「品牌：ROG」/「Brand: Apple」
        for item in bullets:
            m = re.match(r"(?:品牌|Brand|Manufacturer)\s*[:：]\s*(.+)$", item, re.I)
            if m:
                brand = m.group(1).strip()[:60]
                break

    image = node.get("image")
    raw_images = image if isinstance(image, list) else ([image] if image else [])
    # JSON-LD image 既可能是 URL 字符串，也可能是 ImageObject（Allegro {"url": ...}）；统一取 URL
    json_images = []
    for u in raw_images:
        if isinstance(u, str):
            json_images.append(u)
        elif isinstance(u, dict):
            json_images.append(u.get("url") or u.get("contentUrl") or "")
    json_images = [u for u in json_images if u]
    parser._cur_el = ("", "")
    parser._stack = []
    if (profile or {}).get("name") in (
        "rakuten", "coupang", "lazada", "mercari",
        "flipkart", "allegro", "mercadolibre", "otto", "zalando",
        "ozon", "wildberries",
    ):
        # 这些平台 DOM 画廊多是本地占位图（_files/）或被推荐位商品图占据，商品图集主要来自
        # JSON-LD（+ 内嵌 JSON 图集），全部按商品图收集（优先在前）
        parser._primary_now = True
        for u in json_images:
            parser._push_image(urljoin(parser.base_url, u))
        for u in parser.itemprop.get("image", []):
            parser._push_image(urljoin(parser.base_url, u))
        if not parser.images and parser.meta.get("og:image"):
            parser._push_image(urljoin(parser.base_url, parser.meta["og:image"]))
        parser._primary_now = False
    else:
        parser._primary_now = False
        for img in reversed(json_images[:3]):
            parser._push_image(urljoin(parser.base_url, img))

    page_source = b["page"] if parser.seen_content_region else parser.text_parts
    page_text = _filter_chrome(" ".join(_dedup_keep_order(page_source)))[:3000]

    # 图集输出：只把商品图/图文详情图（primary）交给下游审查。
    # others 是页面其他区域的图（推荐位、店铺装修、评论图等），其中可能混入其他商品；
    # 仅在 primary 为空时作为兜底（见 engine Image extraction）。
    # 缩略图已在收集时按尺寸下限剔除，同图多分辨率已折叠为最大那张。
    primary = [u for u, keep in zip(parser.images, parser.image_hints) if keep]
    others = [u for u, keep in zip(parser.images, parser.image_hints) if not keep]

    return {
        "brand": str(brand or ""),
        "seller": seller,
        "officialStore": official_store,
        "name": re.sub(r"\s+", " ", str(name)).strip()[:200],
        "sku": str(node.get("sku") or node.get("mpn") or ""),
        "price": str(price or ""),
        "bullets": bullets,
        "description": re.sub(r"\s+", " ", str(description)).strip()[:2000],
        "specs": [],
        "images": len(parser.images),
        "pageText": page_text,
        "imageUrls": primary[:_IMAGE_LIMIT],
        "secondaryImageUrls": others[:_IMAGE_LIMIT],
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
