"""全局配置：路径与环境变量。"""
from __future__ import annotations

import os
from pathlib import Path

# Agent/ 根目录（app/ 的上一级）
AGENT_ROOT = Path(__file__).resolve().parent.parent
REFERENCES_DIR = AGENT_ROOT / "references"
ASSETS_DIR = AGENT_ROOT / "assets"
SCRIPTS_DIR = AGENT_ROOT / "scripts"

# 数据目录（sqlite + 下载的图片），容器内挂载卷
DATA_DIR = Path(os.environ.get("AGENT_DATA_DIR", AGENT_ROOT / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
IMAGES_DIR = DATA_DIR / "images"
IMAGES_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "compliance.db"

# LLM 环境变量（作为默认 settings 的覆盖项）
ENV_LLM = {
    "apiKey": os.environ.get("LLM_API_KEY", ""),
    "baseUrl": os.environ.get("LLM_BASE_URL", ""),
    "model": os.environ.get("LLM_MODEL", ""),
}

ENV_VISION = {
    "provider": os.environ.get("VISION_PROVIDER", ""),
    "apiKey": os.environ.get("VISION_API_KEY", ""),
    "baseUrl": os.environ.get("VISION_BASE_URL", ""),
    "model": os.environ.get("VISION_MODEL", ""),
}

HTTP_TIMEOUT = float(os.environ.get("HTTP_TIMEOUT", "30"))
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 inGrid/2.0"
)

# 搜索扫描时各平台对应的站点域名（用于 site: 限定搜索）
PLATFORM_DOMAINS = {
    "Amazon": "amazon.com",
    "eBay": "ebay.com",
    "Shopee": "shopee.com",
    "Lazada": "lazada.com",
    "Shopify": "myshopify.com",
    "Temu": "temu.com",
    "Walmart": "walmart.com",
    "AliExpress": "aliexpress.com",
    "Etsy": "etsy.com",
    "Rakuten": "rakuten.co.jp",
    "Mercari": "mercari.com",
    "Coupang": "coupang.com",
    "Flipkart": "flipkart.com",
    "Allegro": "allegro.pl",
    "MercadoLibre": "mercadolibre.com",
    "OTTO": "otto.de",
    "Zalando": "zalando.co.uk",
    "Ozon": "ozon.ru",
    "Wildberries": "wildberries.ru",
    "Taobao": "taobao.com",
    "Tmall": "tmall.com",
    "JD": "jd.com",
}
