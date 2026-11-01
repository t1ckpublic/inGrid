"""报告生成：findings → html-report-data JSON → HTML（复用 scripts/render_html_report.py）。"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import db
from ..config import DATA_DIR, IMAGES_DIR, SCRIPTS_DIR
from . import image_review, review, rules

_SEV_UP = {"Critical": "HIGH", "High": "HIGH", "Medium": "MEDIUM", "Low": "LOW", "Info": "INFO"}

_SOURCES = [
    {"label": "Amazon Seller Central — Product Detail Page Rules", "url": "https://sellercentral.amazon.com/gp/help/external/G200390640"},
    {"label": "FTC — Advertising and Marketing Guides", "url": "https://www.ftc.gov/business-guidance/advertising-marketing"},
    {"label": "EU General Product Safety Regulation (GPSR)", "url": "https://commission.europa.eu/business-economy-euro/product-safety-and-requirements/product-safety/general-product-safety-regulation_en"},
    {"label": "中华人民共和国广告法", "url": "http://www.npc.gov.cn/npc/c30834/201811/77b22cd24d714b6f9e8c9a2f9f4f5c6a.shtml"},
]


def _image_hotspots(product: dict) -> dict[str, Any] | None:
    """对有 OCR 命中违规词的产品图生成热点框（bbox → 百分比）。"""
    ocr_list = product.get("ocr") or []
    if not ocr_list:
        return None
    folder = IMAGES_DIR / product["id"]
    if not folder.exists():
        return None
    images = [p for p in sorted(folder.iterdir()) if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif")]
    if not images:
        return None

    try:
        from PIL import Image

        with Image.open(images[0]) as img:
            width, height = img.size
    except OSError:
        return None

    hotspots = []
    notes = []
    hid = 0
    for region in (ocr_list[0].get("regions") or [])[:24]:
        hits = rules.scan_text(region.get("text", ""), "ocr", lambda: "x")
        if not hits:
            continue
        hid += 1
        bbox = region.get("bbox") or {}
        hotspots.append({
            "id": hid,
            "label": hits[0]["title"][:40],
            "x": round(bbox.get("x", 0) / width * 100, 1),
            "y": round(bbox.get("y", 0) / height * 100, 1),
            "width": max(round(bbox.get("w", 10) / width * 100, 1), 4.0),
            "height": max(round(bbox.get("h", 10) / height * 100, 1), 6.0),
            "style": "solid" if hits[0]["severity"] == "High" else "dashed",
        })
        notes.append({
            "title": f"{hid}｜{hits[0]['title']}",
            "description": f"图中文字「{region.get('text', '')}」命中规则：{hits[0]['regulation']}。{hits[0]['recommendation']}",
        })
        if hid >= 6:
            break

    if not hotspots:
        return None
    return {
        "path": str(images[0]),
        "alt": product.get("data", {}).get("name", "产品图"),
        "hotspots": hotspots,
        "notes": notes,
        "action_required": "删除/替换图中违规文字后重新拍摄或修图，再上架。",
    }


def build_report_data(task: dict, products: list[dict], findings: list[dict], settings: dict) -> dict[str, Any]:
    """按 assets/html-report-data-template.json 结构组装报告数据。"""
    ocr_used = any(p.get("ocr") for p in products)
    counts = {"HIGH": 0, "MEDIUM": 0, "LOW": 0, "INFO": 0}
    for f in findings:
        key = _SEV_UP.get(f.get("severity"), "INFO")
        counts[key] += 1

    level = review.overall_level(findings)
    level_action = {
        "HIGH": "不建议上架：先处理全部 HIGH 级问题，整改后重新审查。",
        "MEDIUM": "暂缓上架：处理 MEDIUM 级问题后可重新评估。",
        "LOW": "可上架但建议优化 LOW/INFO 项，降低被压权重风险。",
        "PASS": "未发现规则库内风险，可按流程上架。",
    }[level]

    first = products[0] if products else {}
    first_data = first.get("data") or {}
    product_names = {p["id"]: (p.get("data") or {}).get("name", p["id"]) for p in products}

    critical_points = [
        {"id": i + 1, "title": f["title"], "description": f["description"]}
        for i, f in enumerate([x for x in findings if x["severity"] in ("Critical", "High")][:3])
    ]

    issues = [
        {
            "location": f"{product_names.get(f.get('productId'), '')} / {f.get('source', '')}",
            "severity": _SEV_UP.get(f.get("severity"), "INFO"),
            "problem": f"{f['title']} — {f['description']}",
            "recommendation": f.get("recommendation", ""),
        }
        for f in findings
    ]

    image_audit = None
    if task.get("type") != "images":
        for p in products:
            image_audit = _image_hotspots(p)
            if image_audit:
                break

    # AI 审核修改意见：取第一个带改写的产品（HTML 报告复用模板 rewrite 段）
    rewrite_data = None
    for p in products:
        rw = p.get("rewrite")
        if rw and (rw.get("title") or rw.get("bullets") or rw.get("description")):
            rewrite_data = {
                "title": rw.get("title", ""),
                "bullets": rw.get("bullets") or [],
                "description": rw.get("description", ""),
            }
            break

    data: dict[str, Any] = {
        "title": f"{task['id']} 跨境电商合规审查报告",
        "meta": {
            "platform": task.get("platform") or ("Exact URL" if task.get("type") == "exact" else "Amazon（默认）"),
            "market": "美国（默认）",
            "content_type": "Listing 文案 + 商品图片",
            "category": "自动识别",
            "review_time": datetime.now().strftime("%Y-%m-%d %H:%M"),
        },
        "original_content": {
            "title": first_data.get("name", ""),
            "bullets": first_data.get("bullets") or [],
        },
        "overall": {
            "level": level,
            "summary": (
                f"本次共审查 {len(products)} 个商品，发现 {len(findings)} 项风险："
                f"HIGH {counts['HIGH']} / MEDIUM {counts['MEDIUM']} / LOW {counts['LOW']} / INFO {counts['INFO']}。"
            ),
            "action": level_action,
        },
        "risk_counts": counts,
        "critical_points": critical_points,
        "issues": issues,
        "coverage": review.coverage_statement(settings, ocr_used),
        "sources": _SOURCES,
        "footer": "本报告由 inGrid 自动生成，仅为运营合规提示，不构成法律意见。",
    }
    if image_audit:
        data["image"] = image_audit
    if task.get("type") == "images":
        data["coverage"] = task.get("coverage") or {
            "path": "本地图片审查（缺少覆盖快照）", "checked": [], "not_checked": ["未记录实际审查覆盖"],
            "complete": False, "warnings": ["实际检测覆盖未知，不能作为通过报告"],
        }
        if task.get("status") != "completed" or not data["coverage"].get("complete"):
            if level == "PASS":
                data["overall"]["level"] = "INCOMPLETE"
            data["overall"]["action"] = "审查不完整：先补齐缺失检查并人工复核，不得据此判定可上架。"
        data["meta"]["content_type"] = "本地商品图片：OCR 文字 + 独立视觉风险提示"
        data["issues"] = [
            {"location": f"{product_names.get(f.get('productId'), '')} / {f.get('imageId', '商品描述')} / {f.get('source', '')}",
             "severity": _SEV_UP.get(f.get("severity"), "INFO"),
             "problem": f"{f['title']} — {f['description']}；证据：{f.get('evidence', '')}（需人工复核）",
             "recommendation": f.get("recommendation", "")}
            for f in findings
        ]
        data.pop("image", None)
        data["image_evidence"] = []
        for product in products:
            ocr_by_id = {r["imageId"]: r for r in product.get("ocr", [])}
            vision_by_id = {r["imageId"]: r for r in product.get("vision", [])}
            for index, filename in enumerate(product.get("data", {}).get("imageFiles", [])):
                image_id = f"IMG-{index + 1}"
                path = IMAGES_DIR / product["id"] / filename
                data["image_evidence"].append({
                    "imageId": image_id, "path": str(path) if path.is_file() else "",
                    "ocr": ocr_by_id.get(image_id, {"text": "", "status": "pending", "message": "未完成"}),
                    "vision": vision_by_id.get(image_id, {"status": "pending", "message": "未完成"}),
                    "findings": [f for f in findings if f.get("productId") == product["id"] and f.get("imageId") == image_id],
                })
    if task.get("type") == "unified":
        finished = task.get("status") == "completed"
        data["coverage"] = task.get("coverage") or {
            "path": "统一扫描（缺少覆盖快照）", "checked": [], "not_checked": ["未记录实际审查覆盖"],
            "complete": False, "warnings": ["实际检测覆盖未知，不能作为通过报告"],
        }
        if not finished or not data["coverage"].get("complete"):
            if level == "PASS":
                data["overall"]["level"] = "INCOMPLETE"
            data["overall"]["action"] = "审查不完整：先补齐缺失检查并人工复核，不得据此判定可上架。"
        # 综合总结置顶；两部分结果并列
        data["synthesis"] = task.get("synthesis")
        data["duplicatesRemoved"] = task.get("duplicatesRemoved") or 0
        shot = next((p for p in products if p.get("channel") == "screenshot"), None)
        data["meta"]["content_type"] = (
            "页面源码 + 截图：OCR + 内置规则 + 文字上下文 + 独立视觉"
            if shot is not None else "页面源码：OCR + 内置规则 + 文字上下文"
        )
        sections = []
        for product in products:
            channel = product.get("channel") or "page"
            part = {
                "key": channel,
                "label": product.get("label") or ("截图审查" if channel == "screenshot" else "页面源码审查"),
                "productId": product.get("id"),
                "name": (product.get("data") or {}).get("name") or product.get("name"),
                "findings": [f for f in findings if f.get("productId") == product.get("id")],
            }
            part["findingCount"] = len(part["findings"])
            if channel == "screenshot":
                part["coverage"] = product.get("coverage") or image_review.coverage(
                    product, rules_done=True, finished=finished)
                ocr_by_id = {r["imageId"]: r for r in product.get("ocr", [])}
                vision_by_id = {r["imageId"]: r for r in product.get("vision", [])}
                evidence = []
                for index, filename in enumerate((product.get("data") or {}).get("imageFiles", [])):
                    image_id = f"IMG-{index + 1}"
                    path = IMAGES_DIR / product["id"] / filename
                    evidence.append({
                        "imageId": image_id, "path": str(path) if path.is_file() else "",
                        "ocr": ocr_by_id.get(image_id, {"text": "", "status": "pending", "message": "未完成"}),
                        "vision": vision_by_id.get(image_id, {"status": "pending", "message": "未完成"}),
                        "findings": [f for f in part["findings"] if f.get("imageId") == image_id],
                    })
                part["image_evidence"] = evidence
            else:
                part["coverage"] = product.get("coverage") or review.coverage_statement(
                    settings, bool(product.get("ocr")))
                part["image"] = image_audit
                part["rewrite"] = rewrite_data
            sections.append(part)
        data["sections"] = sections
        # 合并明细：每条发现标注所属通道，避免两部分混淆；此处为跨来源去重后的最终清单
        labels = {s["productId"]: s["label"] for s in sections}
        data["issues"] = [
            {"location": " / ".join(x for x in (
                labels.get(f.get("productId")), product_names.get(f.get("productId")),
                f.get("imageId") or f.get("source", "")) if x),
             "severity": _SEV_UP.get(f.get("severity"), "INFO"),
             "problem": f"{f['title']} — {f['description']}",
             "recommendation": f.get("recommendation", "")}
            for f in findings
        ]
    if rewrite_data:
        data["rewrite"] = rewrite_data
    return data


def render_report_html(task_id: str) -> str | None:
    """渲染任务级 HTML 报告；任务不存在返回 None。"""
    rec = db.get_record(task_id)
    if not rec:
        return None
    settings = db.get_settings(rec["task"].get("ownerId"))
    data = build_report_data(rec["task"], rec["productList"], rec["findingList"], settings)

    if str(SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_DIR))
    import render_html_report as rhr  # noqa: E402 — 动态路径导入

    return rhr.render_html(data, Path(str(DATA_DIR)))
