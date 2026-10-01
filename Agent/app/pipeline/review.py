"""审查编排：规则引擎 + （可选）LLM/RAG → 统一 findings。"""
from __future__ import annotations

from typing import Any

from . import llm, rules

SEVERITY_ORDER = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3, "Info": 4}


def risk_of(findings: list[dict]) -> str:
    """由 findings 汇总产品风险等级（与 UI riskOf 逻辑一致）。"""
    if not findings:
        return "none"
    rank = min(SEVERITY_ORDER.get(f.get("severity"), 5) for f in findings)
    return ["critical", "high", "medium", "low", "none"][min(rank, 4)]


def overall_level(findings: list[dict]) -> str:
    """SKILL.md 整体评级逻辑：HIGH→HIGH；≥2 MEDIUM→MEDIUM；仅 LOW/INFO→LOW；无→PASS。"""
    if not findings:
        return "PASS"
    ranks = [SEVERITY_ORDER.get(f.get("severity"), 5) for f in findings]
    if min(ranks) <= 1:
        return "HIGH"
    if min(ranks) == 2:
        return "MEDIUM"
    return "LOW"


def collect_texts(product: dict) -> dict[str, str]:
    """把产品记录转成待审查文本集合：{source: text}。"""
    data = product.get("data") or {}
    texts: dict[str, str] = {}
    if data.get("name"):
        texts["product_title"] = str(data["name"])
    bullets = [str(b) for b in (data.get("bullets") or []) if b]
    if bullets:
        texts["bullets"] = "\n".join(bullets)
    if data.get("description"):
        texts["product_description"] = str(data["description"])
    if data.get("pageText"):
        texts["page_text"] = str(data["pageText"])
    for ocr in product.get("ocr") or []:
        if ocr.get("text"):
            texts[f"ocr:{ocr.get('imageId', 'img')}"] = str(ocr["text"])
    return texts


def review_product(product: dict, platform: str, settings: dict, make_id) -> list[dict[str, Any]]:
    """对单个产品执行完整审查：规则引擎（必跑）+ LLM/RAG（配置了才跑）。"""
    texts = collect_texts(product)
    findings: list[dict[str, Any]] = []

    # 1) 内置规则引擎（零接入路径，任何情况下都执行）
    for source, text in texts.items():
        src = source.split(":", 1)[0] if source.startswith("ocr:") else source
        findings.extend(rules.scan_text(text, src, make_id))
    findings = rules.dedupe_findings(findings)

    # 2) LLM + RAG 增强（未配置时返回空，静默降级）
    llm_texts = {k: v for k, v in texts.items() if not k.startswith("ocr:")}
    llm_findings = llm.llm_review(llm_texts, platform, settings, make_id)
    existing_titles = {f["title"].lower() for f in findings}
    for f in llm_findings:
        if f["title"].lower() not in existing_titles:
            findings.append(f)

    for f in findings:
        f["productId"] = product["id"]
    findings.sort(key=lambda f: SEVERITY_ORDER.get(f.get("severity"), 5))
    return findings


def review_text(text: str, platform: str, settings: dict, make_id) -> list[dict[str, Any]]:
    """文本直审（Quick Review 通道）。"""
    pseudo = {"id": "MANUAL", "data": {"name": "", "bullets": [], "description": text, "pageText": ""}, "ocr": []}
    return review_product(pseudo, platform, settings, make_id)


def coverage_statement(settings: dict, ocr_used: bool) -> dict[str, Any]:
    """SKILL.md 必填的检测覆盖声明。"""
    llm_on = llm.llm_configured(settings)
    checked = [
        "文案四维度规则扫描（标题 / 五点 / 描述 / 页面文本）",
        "敏感词库匹配（references/sensitive-words.md，七类风险词条）",
    ]
    if ocr_used:
        checked.append("OCR 图片文字识别（RapidOCR PP-OCRv4，中英文）")
    if llm_on:
        checked.append(f"LLM + RAG 法规知识库审查（模型：{settings.get('llm', {}).get('model', 'unknown')}）")
    return {
        "path": ("LLM 增强（" + settings.get("llm", {}).get("model", "") + "）+ 内置规则库")
        if llm_on
        else "零接入（内置规则库，未配置 LLM 凭据）",
        "checked": checked,
        "not_checked": [
            "外观专利图像比对（未接入 TroHub/睿观等数据源）",
            "图形商标图像比对（未接入数据源）",
            "版权形象图库比对（未接入数据源）",
            "在审未公开专利、刚受理商标、未入库版权登记",
        ],
    }
