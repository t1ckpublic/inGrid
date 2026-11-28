"""OCR 模块：内置 RapidOCR（PP-OCRv4，中英文）+ 可选的 OpenAI 兼容远程视觉 OCR。

- 内置引擎懒加载；依赖不可用时优雅降级（OCR 阶段产出空结果并在覆盖声明中注明），
  保证整条扫描流水线不中断。
- 远程 OCR 走 OpenAI 兼容 chat-completions 的图片输入，把整图交给模型让其逐字输出文字。
- 两种引擎都参与模型池轮询：同类型配置多条时可故障转移（见 pipeline/model_pool.py）。
"""
from __future__ import annotations

import base64
import io
import logging
import threading
from typing import Any

from PIL import Image

from . import model_pool

log = logging.getLogger("ocr")

# 这些 provider 一律使用进程内本地引擎，忽略 baseUrl（避免把本地配置误当远程接口调用）
_LOCAL_PROVIDERS = ("built-in rapidocr", "rapidocr")

_engine = None
_engine_error: str | None = None
_engine_lock = threading.Lock()


def _get_engine():
    global _engine, _engine_error
    if _engine is not None or _engine_error is not None:
        return _engine
    # 并发扫描下多个 worker 会同时首次加载模型，加锁避免重复初始化
    with _engine_lock:
        if _engine is not None or _engine_error is not None:
            return _engine
        try:
            from rapidocr_onnxruntime import RapidOCR

            _engine = RapidOCR()
        except Exception as exc:  # noqa: BLE001 — 任何加载失败都降级
            _engine_error = f"{type(exc).__name__}: {exc}"
            _engine = None
    return _engine


def ocr_available() -> bool:
    return _get_engine() is not None


def ocr_status(settings: dict | None = None) -> dict[str, Any]:
    """当前激活 OCR 配置的可用性；远程引擎不在此处发网络请求（由测试连接探测）。"""
    cfg = _active_ocr_cfg(settings)
    if _is_remote(cfg):
        return {"ok": True, "engine": f"Remote OCR ({cfg.get('model')})",
                "message": "Remote OCR configured; use Test Connection to verify"}
    engine = _get_engine()
    if engine is not None:
        return {"ok": True, "engine": "RapidOCR (PP-OCRv4, zh+en)", "message": "OCR engine ready"}
    return {"ok": False, "engine": None, "message": _engine_error or "OCR engine unavailable"}


def _active_ocr_cfg(settings: dict | None) -> dict:
    return (settings or {}).get("ocr") or {}


def _is_remote(cfg: dict) -> bool:
    """仅当 provider 非本地引擎且填了 baseUrl + model 时才走远程接口。"""
    provider = str(cfg.get("provider") or "").strip().lower()
    if provider in _LOCAL_PROVIDERS:
        return False
    return bool(str(cfg.get("baseUrl") or "").strip() and str(cfg.get("model") or "").strip())


def _detect_language(text: str) -> str:
    """按字符构成粗判主语言。"""
    if not text:
        return "unknown"
    cjk = sum(1 for c in text if "一" <= c <= "鿿")
    kana = sum(1 for c in text if "぀" <= c <= "ヿ")
    latin = sum(1 for c in text if c.isascii() and c.isalpha())
    total = max(cjk + kana + latin, 1)
    if kana / total > 0.3:
        return "ja"
    if cjk / total > 0.3:
        return "zh"
    return "en"


_REMOTE_SYSTEM = (
    "You are an OCR engine. Extract every visible text from the image verbatim, preserving line "
    "breaks and the original language. Do not translate, summarize, explain or add commentary. "
    "Return only the extracted text; return an empty string if the image has no text."
)


def _remote_ocr(cfg: dict, blob: bytes, image_id: str) -> dict[str, Any]:
    """OpenAI 兼容远程 OCR：把整图交给视觉模型逐字输出文字。"""
    from . import llm

    with Image.open(io.BytesIO(blob)) as image:
        width, height = image.size
    data_url = "data:image/png;base64," + base64.b64encode(blob).decode("ascii")
    messages = [
        {"role": "system", "content": _REMOTE_SYSTEM},
        {"role": "user", "content": [
            {"type": "text", "text": "Extract all visible text from this image."},
            {"type": "image_url", "image_url": {"url": data_url}},
        ]},
    ]
    text = llm.chat_once(cfg, messages, timeout=float(cfg.get("timeout") or 60.0), max_tokens=4096,
                         retries=int(cfg.get("retries") or 0), kind="ocr", source="ocr",
                         owner_id=None).strip()
    regions = [{"text": text, "bbox": {"x": 0, "y": 0, "w": width, "h": height}, "confidence": 0.9}] if text else []
    return {
        "imageId": image_id,
        "text": text,
        "language": _detect_language(text),
        "confidence": 0.9 if text else 0.0,
        "regions": regions,
    }


def _local_ocr(blob: bytes, image_id: str) -> dict[str, Any] | None:
    engine = _get_engine()
    if engine is None:
        raise RuntimeError(_engine_error or "OCR engine unavailable")
    img = Image.open(io.BytesIO(blob)).convert("RGB")
    result, _ = engine(_to_array(img))
    if not result:
        return {
            "imageId": image_id,
            "text": "",
            "language": "unknown",
            "confidence": 0.0,
            "regions": [],
        }

    regions = []
    scores = []
    for box, text, score in result:
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        regions.append({
            "text": text,
            "bbox": {
                "x": int(min(xs)),
                "y": int(min(ys)),
                "w": int(max(xs) - min(xs)),
                "h": int(max(ys) - min(ys)),
            },
            "confidence": round(float(score), 3),
        })
        scores.append(float(score))

    full_text = " · ".join(r["text"] for r in regions)
    return {
        "imageId": image_id,
        "text": full_text,
        "language": _detect_language(full_text),
        "confidence": round(sum(scores) / len(scores), 3) if scores else 0.0,
        "regions": regions,
    }


def ocr_image(image_bytes: bytes, image_id: str, settings: dict | None = None) -> dict[str, Any] | None:
    """识别单张图片，返回 UI 需要的 OCR 结构；内容非法（非图片）返回 None。

    多配置：按模型池顺序依次尝试本地/远程引擎，全部失败才返回 None。
    """
    if not image_bytes:
        return None
    try:
        with Image.open(io.BytesIO(image_bytes)) as probe:
            probe.verify()
    except Exception:  # noqa: BLE001 — 非图片内容
        return None

    candidates = model_pool.candidates(settings or {}, "ocr") or [{}]
    last_error: Exception | None = None
    for index, cfg in enumerate(candidates):
        try:
            result = _remote_ocr(cfg, image_bytes, image_id) if _is_remote(cfg) else _local_ocr(image_bytes, image_id)
        except Exception as exc:  # noqa: BLE001 — 单条配置失败即切换下一条
            last_error = exc
            model_pool.report_failure(cfg.get("profileId"), f"{type(exc).__name__}")
            if index < len(candidates) - 1:
                log.warning("model pool [ocr]: profile %s failed (%s), trying next",
                            cfg.get("profileId"), type(exc).__name__)
                continue
            break
        model_pool.report_success(cfg.get("profileId"))
        return result
    log.warning("OCR unavailable: %s", last_error)
    return None


def _to_array(img: Image.Image):
    """PIL → numpy（rapidocr 接受 numpy 数组）。"""
    import numpy as np

    return np.array(img)


def sniff_image_suffix(blob: bytes) -> str:
    """按魔数识别真实图片格式后缀。"""
    if blob[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if blob[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if blob[:4] == b"RIFF" and blob[8:12] == b"WEBP":
        return ".webp"
    if blob[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    return ".png"


def is_image_bytes(blob: bytes) -> bool:
    """校验字节流确实是可解码图片（过滤伪装成图片的错误页/HTML）。"""
    try:
        with Image.open(io.BytesIO(blob)) as img:
            img.verify()
        return True
    except Exception:  # noqa: BLE001
        return False


def image_dimensions(blob: bytes) -> tuple[int, int] | None:
    """返回图片 (宽, 高)；不可解码返回 None。"""
    try:
        with Image.open(io.BytesIO(blob)) as img:
            return img.size
    except Exception:  # noqa: BLE001
        return None


def passes_ocr_prefilter(blob: bytes, min_w: int = 250, min_h: int = 150) -> bool:
    """OCR 前过滤：剔除尺寸过小的图标/按钮图，仅保留可能含商品介绍文字的图。"""
    dims = image_dimensions(blob)
    if dims is None:
        return False
    w, h = dims
    return w >= min_w and h >= min_h


def content_fingerprint(blob: bytes) -> tuple[str, int] | None:
    """内容指纹：(sha256, 64 位 dHash)。

    同一张图在商品页里常有多个链接/多档分辨率（缩略图、webp 与 jpg 各存一份），
    字节完全不同但画面一致。sha256 抓完全相同，dHash 抓缩放/重新编码后的近似重复。
    不可解码时返回 None（调用方按“无法判定”处理，不做去重）。
    """
    import hashlib

    try:
        digest = hashlib.sha256(blob).hexdigest()
        with Image.open(io.BytesIO(blob)) as img:
            gray = img.convert("L")
            resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS")
            small = gray.resize((9, 8), resample)
            if hasattr(small, "get_flattened_data"):  # Pillow 12+
                pixels = list(small.get_flattened_data())
            else:
                pixels = list(small.getdata())
        bits = 0
        for y in range(8):
            row = y * 9
            for x in range(8):
                bits = (bits << 1) | (1 if pixels[row + x] > pixels[row + x + 1] else 0)
        return digest, bits
    except Exception:  # noqa: BLE001 — 指纹失败只是少一层去重，绝不阻断扫描
        return None


def is_duplicate(fingerprint: tuple[str, int] | None, seen: list[tuple[str, int]],
                 max_distance: int = 2) -> bool:
    """与已保留图片比较：sha256 相同即同图；dHash 汉明距离 ≤ 2 视为缩放/重编码的同一张图。

    阈值取 2 是保守值：不同商品图通常相差十几位以上，只有真正同图才会这么接近。
    """
    if fingerprint is None:
        return False
    digest, bits = fingerprint
    for other_digest, other_bits in seen:
        if digest == other_digest:
            return True
        if (bits ^ other_bits).bit_count() <= max_distance:
            return True
    return False


def save_image(product_id: str, index: int, image_bytes: bytes):
    """把下载/生成的图片落盘（按真实格式定后缀），供报告内嵌与 API 展示。返回文件名。"""
    from ..config import IMAGES_DIR

    folder = IMAGES_DIR / product_id
    folder.mkdir(parents=True, exist_ok=True)
    filename = f"{index}{sniff_image_suffix(image_bytes)}"
    path = folder / filename
    path.write_bytes(image_bytes)
    return filename
