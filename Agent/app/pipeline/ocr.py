"""OCR 模块：RapidOCR（PP-OCRv4，中英文）识别商品图/单据文字。

引擎懒加载；依赖不可用时优雅降级（OCR 阶段产出空结果并在覆盖声明中注明），
保证整条扫描流水线不中断。
"""
from __future__ import annotations

import io
from typing import Any

from PIL import Image

_engine = None
_engine_error: str | None = None


def _get_engine():
    global _engine, _engine_error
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


def ocr_status() -> dict[str, Any]:
    engine = _get_engine()
    if engine is not None:
        return {"ok": True, "engine": "RapidOCR (PP-OCRv4, zh+en)", "message": "OCR engine ready"}
    return {"ok": False, "engine": None, "message": _engine_error or "OCR engine unavailable"}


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


def ocr_image(image_bytes: bytes, image_id: str) -> dict[str, Any] | None:
    """识别单张图片，返回 UI 需要的 OCR 结构；失败返回 None。"""
    engine = _get_engine()
    if engine is None:
        return None
    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    except Exception:  # noqa: BLE001 — 非图片内容
        return None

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


def _to_array(img: Image.Image):
    """PIL → numpy（rapidocr 接受 numpy 数组）。"""
    import numpy as np

    return np.array(img)


def save_image(product_id: str, index: int, image_bytes: bytes, suffix: str = ".png"):
    """把下载/生成的图片落盘，供报告内嵌原图热点框使用。"""
    from ..config import IMAGES_DIR

    folder = IMAGES_DIR / product_id
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{index}{suffix}"
    path.write_bytes(image_bytes)
    return path
