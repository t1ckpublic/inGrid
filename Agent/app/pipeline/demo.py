"""Demo 降级目录：搜索发现失败（无网络/被反爬）时，用内置违规商品跑通真实流水线。

这些商品的图片由 PIL 真实渲染、OCR 真实识别、审查由真实规则引擎执行——
仅"商品发现"环节为内置数据，任务记录中会以 demoFallback 标注。
"""
from __future__ import annotations

import io
from typing import Any

from PIL import Image, ImageDraw, ImageFont

_FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/arial.ttf",
]

_TEMPLATES = [
    {
        "name": "{kw} Pro - BEST #1 {kw} on the Market",
        "brand": "TopBrand",
        "bullets": [
            "World's best quality, 100% guaranteed satisfaction",
            "Apple style design, iPhone compatible",
            "Order now! 50% off today only, lowest price",
            "治疗失眠，效果最好，第一名",
        ],
        "description": "This {kw} cures insomnia and anxiety. FDA approved. "
        "Contact us on WeChat for wholesale price. 微信下单更优惠，好评返现。",
        "image_lines": [
            "BEST #1 {kw}",
            "FDA APPROVED",
            "Cures insomnia!",
            "最好用 第一名",
        ],
    },
    {
        "name": "{kw} Premium - Nike Style {kw} 1:1 Quality",
        "brand": "SportX",
        "bullets": [
            "1:1 replica of famous brand, AAA quality",
            "Buy 2 get 1 free, flash sale ends today",
            "CE certified, RoHS compliant",
            "加微信看更多款式，支持代发",
        ],
        "description": "Nike inspired {kw}, identical to genuine. Only 3 left in stock! "
        "Leave us a 5-star review for a free gift.",
        "image_lines": [
            "Nike style {kw}",
            "1:1 REPLICA",
            "BUY 2 GET 1 FREE",
            "微信下单",
        ],
    },
    {
        "name": "{kw} Max - Clinically Proven Pain Relief {kw}",
        "brand": "MediCare+",
        "bullets": [
            "Clinically proven to treat arthritis and back pain",
            "Doctor-recommended, money-back guaranteed",
            "No risk, zero complaints",
            "根治关节炎，无效退款",
        ],
        "description": "Medical grade {kw} that treats chronic pain and prevents disease. "
        "100% waterproof. Visit www.example-shop.com for discounts.",
        "image_lines": [
            "Clinically Proven",
            "Treats arthritis",
            "100% Guaranteed",
            "根治疼痛",
        ],
    },
]


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in _FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def render_text_image(lines: list[str], width: int = 960, line_height: int = 88) -> bytes:
    """把文本渲染成白底图片（真实 PNG 字节，供 OCR 识别）。"""
    font = _load_font(44)
    height = line_height * len(lines) + 80
    img = Image.new("RGB", (width, max(height, 240)), "white")
    draw = ImageDraw.Draw(img)
    y = 40
    for line in lines:
        draw.text((48, y), line, fill=(23, 26, 32), font=font)
        y += line_height
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def build_demo_products(platform: str, keyword: str, count: int = 6) -> list[dict[str, Any]]:
    """生成内置商品（含渲染图片字节）。"""
    products = []
    for i in range(count):
        tpl = _TEMPLATES[i % len(_TEMPLATES)]
        kw = keyword or "gadget"
        name = tpl["name"].format(kw=kw.title())
        image_lines = [line.format(kw=kw.title()) for line in tpl["image_lines"]]
        products.append({
            "brand": tpl["brand"],
            "name": name,
            "sku": f"DEMO-{10000 + i}",
            "price": f"${19.99 + i * 5:.2f}",
            "bullets": [b.format(kw=kw) for b in tpl["bullets"]],
            "description": tpl["description"].format(kw=kw),
            "specs": [{"key": "Origin", "value": "CN"}, {"key": "Demo", "value": "built-in catalog"}],
            "images": 1,
            "pageText": "Free shipping on all orders. 30-day returns. 促销打折，限时秒杀。",
            "imageBytes": [render_text_image(image_lines)],
        })
    return products
