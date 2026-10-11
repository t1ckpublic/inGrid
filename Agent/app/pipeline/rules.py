"""内置规则引擎：解析 references/sensitive-words.md 词条库 + 四维度正则规则。

零凭据默认路径——不依赖任何外部服务即可产出合规 findings。
词条库是 markdown 知识库，运行时解析，知识库更新后重启即生效。
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from ..config import REFERENCES_DIR

# ---------------- 词条库解析 ----------------

# 一级分类（第X类）→ finding 元数据
_CATEGORY_META = {
    "第一类": ("Platform policy", "High", "Platform listing policy — prohibited content"),
    "第二类": ("Restricted claims", "High", "China Advertising Law — prohibited absolute wording"),
    "第三类": ("Restricted claims", "High", "FDA DSHEA / 广告法 — 未经批准的医疗健康声称"),
    "第四类": ("IP / Trademark", "High", "Trademark / IP policy — unauthorized brand reference"),
    "第五类": ("Sensitive content", "High", "Regional content regulations — politically sensitive content"),
    "第六类": ("Import restrictions", "Medium", "Export control / dangerous goods regulations (EAR/ITAR/IATA)"),
    "第七类": ("Restricted claims", "Medium", "FTC advertising guides — unsubstantiated superlatives"),
}

# 二级小节（### 标题关键词）→ 覆盖一级严重度/分类
_SUBCATEGORY_META = {
    "促销/价格": ("Platform policy", "Medium", "Amazon listing policy — pricing & promotional content"),
    "联系方式": ("Platform policy", "High", "Platform listing policy — contact information / external links"),
    "评价操控": ("Platform policy", "High", "Amazon Seller Code of Conduct — review manipulation"),
    "侵权暗示": ("IP / Trademark", "Medium", "Trademark policy — implied brand affiliation"),
    "高风险品牌": ("IP / Trademark", "High", "Trademark / IP policy — unauthorized brand reference"),
    "政治": ("Sensitive content", "High", "Regional content regulations — politically sensitive content"),
    "危险": ("Import restrictions", "Medium", "Dangerous goods / export control regulations"),
    "进出口管制": ("Import restrictions", "Medium", "Export control regulations (EAR/ITAR)"),
    "过度承诺": ("Restricted claims", "Medium", "FTC advertising guides — unsubstantiated claims"),
    "虚假紧迫": ("Misleading pricing", "Medium", "FTC Guides Against Deceptive Pricing"),
}

_SKIP_PAT = re.compile(r"[+\[\]（(].*|.*[：:]$|^\d|^扫描|^本库|^出现|^英文$|^中文$")


def _split_terms(line: str) -> list[str]:
    """把知识库里的一行拆成可匹配词条。"""
    line = line.strip().strip("`*")
    if not line or line.startswith(("#", "-", ">", "常见", "疾病名", "例如")):
        return []
    # 去掉行内说明（括号与 + 后缀，如 "cure, treat（+疾病名）" 中的注释）
    parts = re.split(r"[,，、;；/]|  +", line)
    out = []
    for part in parts:
        term = part.strip().strip("`*。")
        if not term or _SKIP_PAT.match(term):
            continue
        if "+" in term or "[" in term:
            continue
        if len(term) > 30:  # 过滤长说明句
            continue
        out.append(term)
    return out


@lru_cache(maxsize=1)
def load_term_rules() -> list[dict[str, Any]]:
    """从 sensitive-words.md 解析词条规则：{term, category, severity, regulation, source_class}。"""
    path = REFERENCES_DIR / "sensitive-words.md"
    rules: list[dict[str, Any]] = []
    if not path.exists():
        return rules

    top_class = ""
    sub_class = ""
    in_code = False
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("```"):
            in_code = not in_code
            continue
        if not in_code:
            m = re.match(r"^##\s*第[一二三四五六七]类", line)
            if m:
                top_class = line
                sub_class = ""
            elif line.startswith("### "):
                sub_class = line
            continue
        # 代码块内容行
        top_key = ""
        for key in _CATEGORY_META:
            if key in (top_class or ""):
                top_key = key
                break
        if not top_key:
            continue
        category, severity, regulation = _CATEGORY_META[top_key]
        for sub_key, meta in _SUBCATEGORY_META.items():
            if sub_key in (sub_class or ""):
                category, severity, regulation = meta
                break
        for term in _split_terms(line):
            rules.append({
                "term": term,
                "category": category,
                "severity": severity,
                "regulation": regulation,
                "source_class": top_key,
            })
    return rules


# ---------------- 结构化正则规则 ----------------
# (pattern, severity, category, title, description, recommendation, regulation, flags)

_REGEX_RULES: list[tuple[str, str, str, str, str, str, str, int]] = [
    (r"\b(best|#1|no\.?\s?1|number one|top[- ]rated|greatest|ultimate|unbeatable|world'?s best|finest)\b",
     "High", "Restricted claims", "Absolute superlative claim detected",
     "绝对化用语在多数市场广告法中属于违禁词，可能触发下架或处罚。",
     "用事实性、可验证的描述替换绝对化用词。",
     "China Advertising Law — absolute wording; FTC truth-in-advertising", re.I),
    (r"(最好|最棒|最优|最强|最快|最高|最低|最多|第一|首个|首家|独家|顶级|顶尖|极致|唯一|国家级|世界级|全球领先)",
     "High", "Restricted claims", "广告法极限词（中文绝对化用语）",
     "中国广告法明确禁止的绝对化用语，跨境 listing 中文图文同样受平台政策约束。",
     "删除极限词，改为客观参数或可验证事实。",
     "中华人民共和国广告法第九条 — 极限词禁用", 0),
    (r"(https?://|www\.|whatsapp|wechat|telegram|\bkakao\b|微信|公众号|抖音号|二维码|客服电话|联系客服)",
     "High", "Platform policy", "Contact info / external link in listing",
     "主流平台禁止 listing 中出现联系方式、外链与站外导流信息。",
     "移除所有联系方式与外链，仅通过平台站内信沟通。",
     "Amazon/eBay/Shopee listing policies — contact information prohibition", re.I),
    (r"(leave (us )?a? ?(5[- ]star|five[- ]star|positive) (review|feedback)|好评返现|留评返现|五星好评|删除差评|修改评价|rebate.*review|review.*rebate)",
     "High", "Platform policy", "Review manipulation language",
     "引导好评、返现换评属于评论操控，各平台均严厉处罚。",
     "删除全部评论引导话术。",
     "Amazon Seller Code of Conduct — review manipulation", re.I),
    (r"\b(cure[sd]?|treat[sd]?|heal[sd]?|eliminates?|prevents?|fight[sd]?|combat[sd]?)\b.{0,40}\b(cancer|diabetes|arthritis|depression|anxiety|insomnia|hypertension|alzheimer'?s|adhd|autism|eczema|psoriasis|disease|pain)\b",
     "High", "Restricted claims", "Unapproved medical / disease claim",
     "非药品/医疗器械不得声称治疗、预防或缓解疾病，属高法律风险。",
     "删除疾病声称；保健品类仅可使用合规的结构功能声称并附 FDA 免责声明。",
     "FDA DSHEA / FTC health claims; 广告法医疗声称禁令", re.I),
    (r"(治疗|治愈|根治|消除.{0,4}症|防癌|抗癌|降血糖|降血压|治疗失眠|排毒|清毒)",
     "High", "Restricted claims", "医疗功效声称（中文）",
     "中文图文中的疾病治疗声称同样违反广告法与平台政策。",
     "删除疾病治疗声称，改为客观功能描述。",
     "中华人民共和国广告法 — 医疗声称禁令", 0),
    (r"\b(fda[- ]approved|clinically proven|scientifically proven|doctor[- ]recommended|award[- ]winning)\b",
     "High", "Restricted claims", "Unsubstantiated authority endorsement",
     "无真实依据的权威背书（FDA 批准/临床证明/医生推荐）属虚假宣传。",
     "移除背书声称，或提供真实有效的认证证明。",
     "FTC substantiation doctrine; FDA regulations", re.I),
    (r"\b(ce|fcc|rohs|pse|kc|ul|astm|en71)[- ](certified|approved|compliant)\b",
     "Medium", "Certification", "Certification claim requires evidence",
     "认证声称需能提供对应证书，否则构成虚假声称。",
     "确认持有有效证书；无法提供时删除认证声称。",
     "EU CE Marking Directive / FCC equipment authorization", re.I),
    (r"\b(guaranteed|risk[- ]free|100%\s?(guaranteed|satisfaction|safe)|money[- ]back guaranteed|lifetime (warranty|guarantee))\b",
     "Medium", "Restricted claims", "Absolute guarantee claim",
     "无条件绝对保证属于夸大承诺，需真实兑现能力支撑。",
     "改为有限条款保修说明，或删除绝对化保证。",
     "FTC advertising guides — guarantee claims", re.I),
    (r"\b(only \d+ left|selling fast|price going up|limited[- ]time offer|flash sale|lightning deal|today only|last chance|act now|order now)\b",
     "Medium", "Misleading pricing", "False urgency / scarcity claim",
     "无真实依据的紧迫/稀缺话术属于误导性营销。",
     "删除虚假紧迫感话术；确有活动时通过平台官方促销工具设置。",
     "FTC Guides Against Deceptive Pricing", re.I),
    (r"\b(\d+% off|percent off|on sale|clearance|discount|bogo|buy \d+ get \d+|free (shipping|gift|item)|lowest price|best price|cheapest)\b",
     "Medium", "Platform policy", "Promotional pricing content in listing",
     "Amazon 等平台禁止在标题/五点/描述中出现促销与价格信息。",
     "将促销信息移至平台促销工具（Coupon/Deals），listing 正文删除。",
     "Amazon Product Detail Page Rules — pricing/promotion prohibition", re.I),
    (r"(促销|打折|优惠|买一送一|限时|秒杀|抢购|最低价|跳楼价)",
     "Medium", "Platform policy", "促销信息（中文）",
     "listing 中的中文促销话术同样违反平台政策。",
     "删除促销话术，通过平台官方活动呈现优惠。",
     "Platform listing policies — promotional content", 0),
    (r"\bwaterproof\b(?![^.]{0,40}\bip[ -]?[x]?\d)",
     "Low", "Restricted claims", "Waterproof claim without IP rating",
     "防水声称未标注 IP 等级可能构成误导。",
     "标注具体 IP 防护等级（如 IPX7），或改为 water-resistant。",
     "FTC truth-in-advertising; IEC 60529 (IP Code)", re.I),
]


def _match_context(text: str, start: int, end: int, width: int = 60) -> str:
    """截取命中位置上下文作为证据。"""
    lo = max(0, start - width // 2)
    hi = min(len(text), end + width // 2)
    snippet = text[lo:hi].replace("\n", " ").strip()
    return ("…" if lo > 0 else "") + snippet + ("…" if hi < len(text) else "")


# 词条匹配缓存：英文词条用词边界正则，中文用子串
def _term_pattern(term: str) -> re.Pattern:
    if re.search(r"[一-鿿]", term):
        return re.compile(re.escape(term))
    return re.compile(r"(?<![\w])" + re.escape(term) + r"(?![\w])", re.I)


def scan_text(text: str, source: str, make_id) -> list[dict[str, Any]]:
    """对单段文本执行规则扫描，返回 findings（未去重）。"""
    findings: list[dict[str, Any]] = []
    if not text or not text.strip():
        return findings

    # 1) 词条库匹配
    seen_terms: set[str] = set()
    for rule in load_term_rules():
        term = rule["term"]
        key = term.lower()
        if key in seen_terms:
            continue
        pat = _term_pattern(term)
        m = pat.search(text)
        if not m:
            continue
        seen_terms.add(key)
        findings.append({
            "id": make_id(),
            "severity": rule["severity"],
            "category": rule["category"],
            "title": f"敏感词命中：{term}",
            "match": term,
            "description": f"命中敏感词库「{rule['source_class']}」词条“{term}”。出现不等于违规，需结合上下文确认；此类词汇是下架与处罚的高频诱因。",
            "evidence": _match_context(text, m.start(), m.end()),
            "source": source,
            "regulation": rule["regulation"],
            "recommendation": "确认该词在当前语境下是否必要；建议删除或替换为中性表达。",
            "status": "Open",
        })

    # 2) 结构化正则规则
    for pattern, severity, category, title, desc, rec, regulation, flags in _REGEX_RULES:
        m = re.search(pattern, text, flags)
        if not m:
            continue
        findings.append({
            "id": make_id(),
            "severity": severity,
            "category": category,
            "title": title,
            "match": m.group(0),
            "description": desc,
            "evidence": _match_context(text, m.start(), m.end()),
            "source": source,
            "regulation": regulation,
            "recommendation": rec,
            "status": "Open",
        })
    return findings


def dedupe_findings(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按 (title, source) 去重，避免同一段落重复刷屏。"""
    seen: set[tuple[str, str]] = set()
    out = []
    for f in findings:
        key = (f["title"], f["source"])
        if key in seen:
            continue
        seen.add(key)
        out.append(f)
    return out


# 同一问题跨来源合并时，证据保留优先级：标题 > 要点 > 描述 > 页面文本 > OCR
_SOURCE_PRIORITY = {"product_title": 0, "bullets": 1, "product_description": 2, "page_text": 3, "ocr": 4}


def merge_across_sources(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """同一命中跨文本来源只保留一条 finding。

    规则引擎按来源分别扫描，同一个词在标题、要点、描述、页面文本里各报一条会刷屏
    （eBay 商品页「Apple」一词曾产生 4 条重复 finding）。合并后保留优先级最高
    来源的 source/evidence/match，全部出现位置记入 sources 字段。
    """
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for f in findings:
        key = (str(f.get("title")), str(f.get("category")))
        base = merged.get(key)
        if base is None:
            f["sources"] = [str(f.get("source") or "")]
            merged[key] = f
            continue
        src = str(f.get("source") or "")
        if src not in base["sources"]:
            base["sources"].append(src)
        if _SOURCE_PRIORITY.get(src, 9) < _SOURCE_PRIORITY.get(str(base.get("source") or ""), 9):
            base["source"] = f.get("source")
            base["evidence"] = f.get("evidence")
            base["match"] = f.get("match")
    return list(merged.values())
