"""报告生成：findings → html-report-data JSON → HTML（复用 scripts/render_html_report.py）。"""
from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import db
from ..config import DATA_DIR, IMAGES_DIR, SCRIPTS_DIR
from . import image_review, review, rules, synthesis

_SEV_UP = {"Critical": "HIGH", "High": "HIGH", "Medium": "MEDIUM", "Low": "LOW", "Info": "INFO"}

_SOURCES = [
    {"label": "Amazon Seller Central — Product Detail Page Rules", "url": "https://sellercentral.amazon.com/gp/help/external/G200390640"},
    {"label": "FTC — Advertising and Marketing Guides", "url": "https://www.ftc.gov/business-guidance/advertising-marketing"},
    {"label": "EU General Product Safety Regulation (GPSR)", "url": "https://commission.europa.eu/business-economy-euro/product-safety-and-requirements/product-safety/general-product-safety-regulation_en"},
    {"label": "中华人民共和国广告法", "url": "http://www.npc.gov.cn/npc/c30834/201811/77b22cd24d714b6f9e8c9a2f9f4f5c6a.shtml"},
]


_SEV_RANK = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3, "Info": 4}


def _severity_rank(finding: dict) -> int:
    return _SEV_RANK.get(str(finding.get("severity") or ""), 9)


# 概览结论按发现对象归纳，顺序即展示优先级（与参考稿“屏幕、处理器和赠礼条件”一致）
_TOPIC_RULES = [
    ("屏幕", re.compile(r"4K|分辨率|屏幕|1080|护眼", re.I)),
    ("处理器", re.compile(r"i9|i7|酷睿|CPU|处理器|英特尔|Intel Core", re.I)),
    ("赠礼条件", re.compile(r"赠礼|赠品|好礼|礼品|评价|六选二|促销|赠送", re.I)),
    ("资质与认证", re.compile(r"CCC|认证|能效|证书|检测报告|资质", re.I)),
    ("品牌与素材", re.compile(r"商标|品牌|Intel|Adobe|游戏|软件|素材|授权", re.I)),
    ("规格标注", re.compile(r"内存|硬盘|存储|48\+2TB|规格", re.I)),
    ("电池续航", re.compile(r"电池|续航|待机|快充|mAh", re.I)),
    ("比较性表述", re.compile(r"比较|别家|最好|第一|绝对|顶级", re.I)),
]


def _advice_line(level: str, findings: list[dict]) -> str:
    pool = [f for f in findings if str(f.get("severity")) in ("Critical", "High")] or findings
    text = "\n".join(" ".join(str(v) for v in (
        f.get("title"), f.get("description"), f.get("category"),
        " ".join(f.get("categories") or []),
    ) if v) for f in pool)
    topics = [name for name, pattern in _TOPIC_RULES if pattern.search(text)][:3]
    if not topics:
        return {
            "HIGH": "不建议上架：先处理全部 HIGH 级问题，整改后重新审查。",
            "MEDIUM": "暂缓上架：处理 MEDIUM 级问题后可重新评估。",
            "LOW": "可上架但建议优化 LOW/INFO 项，降低被压权重风险。",
            "PASS": "未发现规则库内风险，可按流程上架。",
        }.get(level, "请人工复核后决定是否上架。")
    phrase = "、".join(topics[:-1]) + "和" + topics[-1] if len(topics) > 1 else topics[0]
    if level in ("HIGH", "CRITICAL"):
        return f"建议核实{phrase}，完成复核后再上架。"
    if level == "MEDIUM":
        return f"建议核实{phrase}后再上架。"
    if level == "LOW":
        return f"建议优化{phrase}，降低被平台压权重的风险。"
    return "未发现规则库内风险；这不代表已核实授权或法律合规。"


def _covers(finding: dict, image_id: str) -> bool:
    """该发现是否覆盖这张图：合并后的条目会带 images 列表，未合并的只有 imageId。"""
    return image_id in (finding.get("images") or [finding.get("imageId")])


def strip_context_only_findings(findings: list[dict], products: list[dict]) -> list[dict]:
    """把“只谈标题/描述、本图没有”的问题从图片名下摘掉（旧报告读取时也生效）。"""
    by_id = {p.get("id"): p for p in products}
    for finding in findings:
        image_id = finding.get("imageId")
        if not image_id:
            continue
        product = by_id.get(finding.get("productId"))
        if not product:
            continue
        text = next((o.get("text") or "" for o in product.get("ocr") or []
                     if o.get("imageId") == image_id), "")
        name = product.get("name") or (product.get("data") or {}).get("name") or ""
        description = (product.get("data") or {}).get("description") or ""
        if image_review.is_context_only(finding, name, description, text):
            finding.pop("imageId", None)
            finding.pop("images", None)
            finding["contextOnly"] = True
    return findings


def build_finding_index(stored: list[dict], merged: list[dict]) -> list[dict]:
    """原始发现对照索引：F-001… 按原始顺序，关联到复核事项 R-001…。

    stored 是落库的发现（可能是合并后的条目，带 members）；merged 是最终
    复核清单（已按等级排序）。返回每行原始发现的来源、原等级、摘要、关联 R 编号。
    """
    ref: dict[str, str] = {}
    for index, item in enumerate(merged, start=1):
        rid = f"R-{index:03d}"
        for mid in (item.get("memberIds") or [item.get("id")]):
            if mid:
                ref[str(mid)] = rid
    flat: list[dict] = []
    seen: set[str] = set()
    for item in stored:
        for member in (item.get("members") or [item]):
            mid = member.get("id")
            if not mid or mid in seen:
                continue
            seen.add(mid)
            flat.append(member)
    # 原报告的卡片是按等级展示的，索引沿用同一顺序，F-001 起为高等级
    flat.sort(key=_severity_rank)
    return [
        {
            "number": f"F-{number:03d}",
            "source": member.get("source") or "",
            "severity": member.get("severity") or "Info",
            "title": member.get("title") or member.get("description") or "",
            "imageId": member.get("imageId") or "",
            "review": ref.get(str(member.get("id")), ""),
        }
        for number, member in enumerate(flat, start=1)
    ]


def _join_sentences(items: list[Any]) -> str:
    parts = [str(x).strip().rstrip("。；;") for x in items if x]
    return "；".join(parts)


def _coverage_view(task: dict, products: list[dict], findings: list[dict],
                   coverage: dict, settings: dict) -> dict[str, Any]:
    """「扫描覆盖与判定依据」：对象 / 审查路径 / 覆盖限制 / 规则适用 / 统计口径。"""
    first = products[0] if products else {}
    if task.get("type") == "images":
        count = sum(len((p.get("data") or {}).get("imageFiles") or []) for p in products)
        obj = f"本地上传商品图片 {count} 张，按同一商品审查。"
        obj_url = ""
    else:
        url = str(task.get("target") or first.get("url") or "")
        pid = re.search(r"[?&]id=(\d+)", url)
        sku = re.search(r"[?&]skuId=(\d+)", url)
        bits = []
        if pid:
            bits.append(f"商品 {pid.group(1)}")
        if sku:
            bits.append(f"入口链接含 SKU {sku.group(1)}")
        if not bits:
            bits.append(f"{task.get('platform') or '平台'}商品页")
        bits.append("页面同时展示多种配置，复核时按宣称实际对应的版本核验")
        obj = "。".join(bits) + "。"
        obj_url = url if url.startswith("http") else ""

    model = ((settings.get("llm") or {}).get("model")
             or (settings.get("vision") or {}).get("model") or "")
    path_bits = [coverage.get("path") or "未注明审查路径",
                 "OCR 使用 RapidOCR PP-OCRv4（中英文）"]
    if task.get("type") == "unified":
        path_bits.append("视觉审查与 LLM + RAG 法规知识库审查" + (f"（模型 {model}）" if model else ""))
    llm_rules = task.get("llmRules") or {}
    if llm_rules.get("status") == "matched" and llm_rules.get("matched"):
        path_bits.append("LLM 输入规则：" + "、".join(str(m.get("name")) for m in llm_rules["matched"]))
    else:
        path_bits.append("LLM 输入规则使用默认配置")
    path_line = _join_sentences(path_bits) + "。"

    total = 0
    candidates = 0
    duplicates = 0
    failed: list[str] = []
    excluded: list[str] = []
    for product in products:
        data = product.get("data") or {}
        files = data.get("imageFiles") or []
        candidates += int(data.get("candidateImages") or 0)
        duplicates += int(data.get("duplicateImages") or 0)
        for item in data.get("excludedImages") or []:
            excluded.append(f"{item.get('imageId')}（{item.get('reason')}）")
        if data.get("excludedUrlImages"):
            excluded.append(f"{data['excludedUrlImages']} 张平台素材")
        vision = {v.get("imageId"): v for v in product.get("vision") or []}
        for index in range(len(files)):
            image_id = f"IMG-{index + 1}"
            total += 1
            entry = vision.get(image_id)
            if entry and entry.get("status") not in ("completed", "not_needed", "skipped"):
                failed.append(f"{image_id} 视觉审查未完成（{entry.get('message') or entry.get('status')}）")
    limit_bits: list[Any] = []
    if total:
        detail = f"{total} 处图片文字均已送审"
        if candidates:
            detail = f"页面检出 {candidates} 张图片，去重与尺寸过滤后保留 {total} 张送审"
            if duplicates:
                detail += f"（合并重复 {duplicates} 张）"
        limit_bits.append(detail)
    if excluded:
        limit_bits.append("已排除：" + _join_sentences(excluded))
    limit_bits.extend(failed)
    # 逐图失败已在上面逐条列出，不再重复 IMG-xx 的覆盖警告
    gaps = [x for x in (coverage.get("not_checked") or [])
            if x and not re.match(r"^IMG-\d+", str(x))]
    if gaps:
        limit_bits.append("未覆盖：" + _join_sentences(gaps))
    warnings = [x for x in (coverage.get("warnings") or [])
                if x and not re.match(r"^IMG-\d+", str(x))
                and "任务未完成" not in str(x)]
    for warning in warnings:
        if warning not in gaps:
            limit_bits.append(warning)
    limits_line = _join_sentences(limit_bits) + "。"

    rules_line = (
        f"以本商品的平台（{task.get('platform') or '目标平台'}）、类目、销售地区及活动时间核对有效规则；"
        "发现中引用的法规需先确认适用场景。建议复核商品描述、知识产权、促销评价及产品资质规则，"
        "记录版本、条款与适用理由。"
    )

    original = sum(len(f.get("members") or [f]) for f in findings)
    merged_away = max(0, original - len(findings))
    exact = int(task.get("duplicatesRemoved") or 0)
    stats_line = (
        f"原始发现 {original} 条；按风险对象归并为 {len(findings)} 项复核事项"
        f"（合并 {merged_away} 条重复，含证据不足的线索）。"
    )
    if exact and exact != merged_away:
        stats_line += f"扫描阶段另按相同文本合并 {exact} 条重复。"
    stats_line += "复合发现可能关联多张图片或多个类目，关联数不能相加作为风险总数。"

    return {
        "object": obj,
        "objectUrl": obj_url,
        "path": path_line,
        "limits": limits_line,
        "rules": rules_line,
        "stats": stats_line,
    }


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
    # 同一风险被多张图/多来源反复命中时只保留一条（与页面列表同一套归并规则）。
    # 同时保留原始发现清单，供“原始发现对照索引”使用。
    stored = strip_context_only_findings(list(findings), products)
    findings, _merged_away = synthesis.dedupe(stored)
    findings.sort(key=_severity_rank)
    ocr_used = any(p.get("ocr") for p in products)
    counts = {"HIGH": 0, "MEDIUM": 0, "LOW": 0, "INFO": 0}
    for f in findings:
        key = _SEV_UP.get(f.get("severity"), "INFO")
        counts[key] += 1

    level = review.overall_level(findings)
    level_action = _advice_line(level, findings)

    first = products[0] if products else {}
    first_data = first.get("data") or {}
    product_names = {p["id"]: (p.get("data") or {}).get("name", p["id"]) for p in products}

    critical_points = [
        {"id": i + 1, "title": f["title"], "description": f["description"]}
        for i, f in enumerate([x for x in findings if x["severity"] in ("Critical", "High")][:3])
    ]

    def _issue(item: dict, location: str) -> dict:
        """报告展示用的一条发现：保留类别/来源/证据/法规/图片，供复核卡片展开。"""
        return {
            "location": location,
            "severity": _SEV_UP.get(item.get("severity"), "INFO"),
            "title": item.get("title") or item.get("problem") or "",
            "description": item.get("description") or "",
            "problem": f"{item['title']} — {item['description']}",
            "recommendation": item.get("recommendation", ""),
            "regulation": item.get("regulation", ""),
            "evidence": item.get("evidence", ""),
            "category": item.get("category", ""),
            "source": item.get("source", ""),
            "imageId": item.get("imageId"),
            "images": item.get("images") or ([item["imageId"]] if item.get("imageId") else []),
            "categories": item.get("categories") or ([item["category"]] if item.get("category") else []),
            "mergedCount": item.get("mergedCount") or 1,
            "status": item.get("status", ""),
            "productId": item.get("productId"),
        }

    issues = [
        _issue(f, f"{product_names.get(f.get('productId'), '')} / {f.get('source', '')}")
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
            # 有发现时保留针对性建议；无发现才用“审查不完整”提示，避免把缺口当通过
            if level == "PASS":
                data["overall"]["level"] = "INCOMPLETE"
                data["overall"]["action"] = "审查不完整：先补齐缺失检查并人工复核，不得据此判定可上架。"
        data["meta"]["content_type"] = "本地商品图片：OCR 文字 + 独立视觉风险提示"
        data["issues"] = [
            _issue(f, f"{product_names.get(f.get('productId'), '')} / {f.get('imageId', '商品描述')} / {f.get('source', '')}")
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
                    "findings": [f for f in findings if f.get("productId") == product["id"] and _covers(f, image_id)],
                })
    if task.get("type") == "unified":
        finished = task.get("status") == "completed"
        data["coverage"] = task.get("coverage") or {
            "path": "统一扫描（缺少覆盖快照）", "checked": [], "not_checked": ["未记录实际审查覆盖"],
            "complete": False, "warnings": ["实际检测覆盖未知，不能作为通过报告"],
        }
        if not finished or not data["coverage"].get("complete"):
            # 有发现时保留针对性建议；无发现才用“审查不完整”提示，避免把缺口当通过
            if level == "PASS":
                data["overall"]["level"] = "INCOMPLETE"
                data["overall"]["action"] = "审查不完整：先补齐缺失检查并人工复核，不得据此判定可上架。"
        # 综合总结置顶；去重说明紧随其后
        data["synthesis"] = task.get("synthesis")
        data["duplicatesRemoved"] = task.get("duplicatesRemoved") or 0
        mode = task.get("mode") or "rules"
        data["meta"]["content_type"] = (
            "页面源码 + 页面图片：OCR + 内置规则 + 文字上下文 + 独立视觉"
            if mode == "vision"
            else "页面源码 + 页面图片：OCR + 内置规则 + 文字上下文"
            if mode == "llm"
            else "页面源码：内置规则文字匹配"
        )
        sections = []
        for product in products:
            part = {
                "key": product.get("channel") or "page",
                "label": product.get("label") or "页面源码审查",
                "productId": product.get("id"),
                "name": (product.get("data") or {}).get("name") or product.get("name"),
                "findings": [f for f in findings if f.get("productId") == product.get("id")],
            }
            part["findingCount"] = len(part["findings"])
            part["coverage"] = product.get("coverage") or review.coverage_statement(
                settings, bool(product.get("ocr")))
            part["image"] = image_audit
            part["rewrite"] = rewrite_data
            # 页面图片审查证据：逐图 OCR / 文字上下文 / 独立视觉状态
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
                    "findings": [f for f in part["findings"] if _covers(f, image_id)],
                })
            part["image_evidence"] = evidence
            sections.append(part)
        data["sections"] = sections
        # 合并明细：去重后的最终清单（页面文字与页面图片两条路径已合并）
        data["issues"] = [
            _issue(f, " / ".join(x for x in (
                product_names.get(f.get("productId")),
                f.get("imageId") or f.get("source", "")) if x))
            for f in findings
        ]
    if rewrite_data:
        data["rewrite"] = rewrite_data
    data["finding_index"] = build_finding_index(stored, findings)
    if data.get("coverage"):
        data["coverage_view"] = _coverage_view(task, products, findings, data["coverage"], settings)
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
