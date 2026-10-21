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
    findings = rules.merge_across_sources(findings)  # 同一命中跨标题/要点/描述/页面文本只留一条

    # 2) 自有品牌确定性降级：命中词与商品品牌/卖家/官方店一致 → Info
    data = product.get("data") or {}
    ocr_texts = [str(o.get("text") or "") for o in (product.get("ocr") or [])]
    findings = _downgrade_own_brand(
        findings,
        brand=str(data.get("brand") or ""),
        product_name=str(data.get("name") or ""),
        seller=str(data.get("seller") or ""),
        official_store=bool(data.get("officialStore")),
        ocr_texts=ocr_texts,
    )

    # 2.5) 二手/转售平台从宽：个人卖家转售正品，品牌/价格表述多为对商品的客观描述
    findings = _relax_used_platform(findings, platform)

    # 3) LLM 逐条复核（配置了才跑）：来源/语境/商家合理性判决
    #    ownBrand 已确定性解决，不再重复送审
    candidates = [f for f in findings if not f.get("ownBrand")]
    verdicts = llm.adjudicate_findings(
        texts, candidates, str(data.get("name") or ""), str(data.get("brand") or ""),
        platform, settings, seller=str(data.get("seller") or ""),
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


# 品牌家族：母公司/品牌 ↔ 旗下产品线（覆盖敏感词库第四类的高频品牌）
_BRAND_FAMILY = {
    "microsoft": {"xbox", "surface", "windows"},
    "apple": {"iphone", "ipad", "macbook", "imac", "airpods", "apple watch", "ios"},
    "samsung": {"galaxy", "note", "bixby"},
    "google": {"pixel", "android", "nest", "chromecast"},
    "sony": {"playstation", "walkman", "bravia"},
    "nintendo": {"mario", "zelda", "splatoon", "switch"},
    "disney": {"marvel", "star wars", "pixar", "mickey mouse", "spider-man"},
    "meta": {"facebook", "instagram", "whatsapp", "oculus"},
    "nike": {"jordan", "air force", "air max", "swoosh"},
    "adidas": {"yeezy", "stan smith", "superstar"},
    "amazon": {"kindle", "alexa", "fire tv", "echo"},
    "lego": {"lego"},
    "pokemon": {"pokémon", "pikachu"},
    "sanrio": {"hello kitty", "doraemon"},
}

# 授权/官方证据词（OCR 图片文字中与品牌词共现即视为授权线索）
_AUTH_WORDS = ("授权", "官方", "旗舰", "正品", "authorized", "official", "licensed", "genuine")


def _family_of(term_key: str) -> set[str]:
    """返回 term 所属品牌家族的全部成员 key（含自身）。"""
    for parent, children in _BRAND_FAMILY.items():
        members = {parent, *children}
        keys = {re.sub(r"[^\w一-鿿]", "", m.lower()) for m in members}
        if term_key in keys:
            return keys
    return {term_key}


def _related_to_brand(match_key: str, brand_key: str) -> bool:
    """命中词与品牌是否相关：直接一致，或同属一个品牌家族。"""
    if not match_key or not brand_key:
        return False
    if match_key in brand_key or brand_key in match_key:
        return True
    family = _family_of(match_key)
    return brand_key in family


def _ocr_shows_authorization(match: str, ocr_texts: list[str]) -> bool:
    """OCR 图片文字中品牌词与授权词共现 → 授权线索（如店铺介绍图显露 Xbox 授权）。"""
    if not match:
        return False
    for text in ocr_texts:
        if not text:
            continue
        low = text.lower()
        if match.lower() in low and any(w in text or w.lower() in low for w in _AUTH_WORDS):
            return True
    return False


def _downgrade_own_brand(
    findings: list[dict],
    brand: str,
    product_name: str = "",
    seller: str = "",
    official_store: bool = False,
    ocr_texts: list[str] | None = None,
) -> list[dict]:
    """自有品牌命中降级（确定性规则，无需 LLM）：
    - 命中词与品牌名/卖家名一致，或同属品牌家族（Microsoft 店卖 Xbox、Apple 店卖 AirPods）
    - 品牌名与命中词在标题中相邻（三星 Galaxy Tab → Galaxy 属品牌产品线）
    - 官方店（byline 含 official/旗舰/官方/自营）且命中词与品牌家族相关
    - OCR 图片文字显示品牌授权信息（授权/官方/旗舰/authorized…与命中词共现）
    """
    brand_key = re.sub(r"[^\w一-鿿]", "", brand.lower())
    seller_key = re.sub(r"[^\w一-鿿]", "", seller.lower())
    identities = [k for k in (brand_key, seller_key) if len(k) >= 2]
    if not identities and not official_store:
        return findings
    out = []
    for f in findings:
        match = str(f.get("match") or "")
        match_key = re.sub(r"[^\w一-鿿]", "", match.lower())
        reason = ""
        if f.get("category") == "IP / Trademark" and match_key:
            if any(_related_to_brand(match_key, k) for k in identities):
                reason = f"命中词“{match}”与商品品牌/卖家「{brand or seller}」一致或同属品牌家族，属品牌方/产品线正当使用"
            elif product_name and brand and brand.lower() in product_name.lower():
                gap = _word_gap(product_name, brand, match)
                if gap is not None and gap <= 3:
                    reason = f"命中词“{match}”与品牌「{brand}」在标题中相邻（词距 {gap}），属品牌产品线正当使用"
            elif official_store and any(_related_to_brand(match_key, k) for k in identities):
                reason = f"店铺为官方店（{seller or brand}），命中词“{match}”属品牌方正当使用"
            elif _ocr_shows_authorization(match, ocr_texts or []):
                reason = f"图片文字显示「{match}」授权/官方信息，初步判定为授权使用"
        if reason:
            f = {
                **f,
                "severity": "Info",
                "description": reason + "。",
                "recommendation": "无需处理；若非品牌授权店铺销售，请提供授权证明。",
                "status": "Reviewed",
                "ownBrand": True,
            }
        out.append(f)
    return out


# 二手/转售平台（C2C，个人卖家）：规则匹配从宽
# - 个人卖家转售正品，品牌词用于指代商品本身，不构成品牌方/商家营销
# - C2C 允许议价/降价，「限时/促销」类表述不属于平台禁止的商家 listing 促销
_USED_PLATFORMS = {"mercari"}
_USED_RELAX_CATEGORY = {"IP / Trademark": "Low", "Misleading pricing": "Low"}


def _relax_used_platform(findings: list[dict], platform: str) -> list[dict]:
    """二手/转售平台降级：把品牌商标、误导性价格类命中降到 Low 并标注「二手」语境，
    避免个人卖家转售正品时的品牌/价格表述被当作商家侵权营销误报。"""
    if str(platform or "").strip().lower() not in _USED_PLATFORMS:
        return findings
    out = []
    for f in findings:
        target = _USED_RELAX_CATEGORY.get(str(f.get("category") or ""))
        if (not target or f.get("ownBrand")
                or SEVERITY_ORDER.get(f.get("severity"), 5) >= SEVERITY_ORDER.get(target, 5)):
            # 非放宽类别 / 已按自有品牌处理 / 严重度已不高于目标级别 → 保持原样
            out.append(f)
            continue
        out.append({
            **f,
            "severity": target,
            "description": str(f.get("description") or "")
            + "（二手平台：个人卖家转售，品牌/价格表述多为对商品本身的客观描述，非品牌方或商家营销文案。）",
            "recommendation": "人工确认是否为个人转售；如为品牌方或商家账号，仍按常规标准处理。",
            "usedPlatform": True,
        })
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
