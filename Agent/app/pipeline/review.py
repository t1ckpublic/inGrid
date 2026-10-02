"""审查编排：规则引擎初筛 → 自有品牌降级 → LLM 复核 → 统一 findings。"""
from __future__ import annotations

import re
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
    """对单个产品执行完整审查：规则引擎初筛 → 自有品牌降级 → （可选）LLM 逐条复核。"""
    texts = collect_texts(product)
    findings: list[dict[str, Any]] = []

    # 1) 内置规则引擎初筛（零接入路径，任何情况下都执行）
    for source, text in texts.items():
        src = source.split(":", 1)[0] if source.startswith("ocr:") else source
        findings.extend(rules.scan_text(text, src, make_id))
    findings = rules.dedupe_findings(findings)

    # 2) 自有品牌确定性降级：命中词与商品品牌一致（Samsung 店卖 Galaxy）→ Info
    data = product.get("data") or {}
    findings = _downgrade_own_brand(findings, str(data.get("brand") or ""), str(data.get("name") or ""))

    # 3) LLM 逐条复核（配置了才跑）：来源/语境/商家合理性判决
    verdicts = llm.adjudicate_findings(
        texts, findings, str(data.get("name") or ""), str(data.get("brand") or ""), platform, settings
    )
    if verdicts:
        findings = _apply_verdicts(findings, verdicts)

    # 4) LLM 补充发现（规则之外的上下文风险）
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


def _word_gap(text: str, a: str, b: str) -> int | None:
    """a、b 两个词在 text 中最近出现的词距；任一未出现返回 None。"""
    words = re.findall(r"[\w一-鿿]+", text.lower())
    pos_a = [i for i, w in enumerate(words) if w == a.lower()]
    pos_b = [i for i, w in enumerate(words) if w == b.lower()]
    if not pos_a or not pos_b:
        return None
    return min(abs(i - j) for i in pos_a for j in pos_b)


def _downgrade_own_brand(findings: list[dict], brand: str, product_name: str = "") -> list[dict]:
    """自有品牌命中降级（确定性规则，无需 LLM）：
    - 命中词与品牌名一致（Samsung → Samsung）
    - 品牌名与命中词在标题中相邻（三星 Galaxy Tab → Galaxy 属品牌产品线）
    """
    brand_key = re.sub(r"[^\w一-鿿]", "", brand.lower())
    if len(brand_key) < 2:
        return findings
    out = []
    for f in findings:
        match = str(f.get("match") or "")
        match_key = re.sub(r"[^\w一-鿿]", "", match.lower())
        is_own = False
        if f.get("category") == "IP / Trademark" and match_key:
            if match_key in brand_key or brand_key in match_key:
                is_own = True
            elif product_name and brand.lower() in product_name.lower():
                gap = _word_gap(product_name, brand, match)
                # 品牌与命中词同现标题且词距 ≤3（如 Samsung Galaxy Tab）
                is_own = gap is not None and gap <= 3
        if is_own:
            f = {
                **f,
                "severity": "Info",
                "description": (
                    f"命中词“{match}”与商品自有品牌「{brand}」一致（品牌方/产品线正当使用），"
                    "非侵权宣传。"
                ),
                "recommendation": "无需处理；若非品牌授权店铺销售，请提供授权证明。",
                "status": "Reviewed",
                "ownBrand": True,
            }
        out.append(f)
    return out


_SEV_FROM_UP = {"HIGH": "High", "MEDIUM": "Medium", "LOW": "Low", "INFO": "Info"}


def _apply_verdicts(findings: list[dict], verdicts: dict[str, dict]) -> list[dict]:
    """应用 LLM 判决：not_violation 移除；violation 用上下文重写说明；uncertain 标记复核。"""
    kept = []
    for f in findings:
        v = verdicts.get(f["id"])
        if not v:
            kept.append(f)
            continue
        if v["verdict"] == "not_violation":
            continue  # AI 复核不违规，移除误报
        sev = _SEV_FROM_UP.get(str(v.get("severity", "")).upper())
        f = {
            **f,
            "severity": sev or f["severity"],
            "description": str(v.get("description") or v.get("reason") or f["description"]),
            "recommendation": str(v.get("recommendation") or f["recommendation"]),
            "aiReviewed": True,
            "aiReason": str(v.get("reason") or ""),
        }
        if v["verdict"] == "uncertain":
            f["status"] = "Needs review"
        kept.append(f)
    return kept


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
