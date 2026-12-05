"""LLM 输入规则：按平台/市场/品类/语言匹配用户自定义规则，向扫描注入知识库与审查侧重。

规则在任务创建时解析并快照到 task["llmRules"]，之后修改规则不影响历史任务的可追溯性。
命中规则时通过 settings["_kbIds"] / settings["_promptHint"] 透传给 LLM 流水线。
"""
from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from .. import db

_MAX_HINTS = 3
_HINT_CHARS = 500

# 市场别名归一：规则里可能写“欧盟/EU/Europe”，扫描里可能写“EU”，统一成同一 key 再比较
_MARKET_ALIASES = {
    "us": "us", "usa": "us", "united states": "us", "美国": "us", "北美": "us",
    "eu": "eu", "europe": "eu", "european union": "eu", "欧盟": "eu", "欧洲": "eu",
    "uk": "uk", "united kingdom": "uk", "great britain": "uk", "英国": "uk",
    "jp": "jp", "japan": "jp", "日本": "jp",
    "ca": "ca", "canada": "ca", "加拿大": "ca",
    "au": "au", "australia": "au", "澳大利亚": "au",
    "mx": "mx", "mexico": "mx", "墨西哥": "mx",
    "br": "br", "brazil": "br", "巴西": "br",
    "in": "in", "india": "in", "印度": "in",
    "sg": "sg", "singapore": "sg", "新加坡": "sg",
}

# 欧盟国家顶级域名 → EU 市场
_EU_TLDS = {
    "de", "fr", "it", "es", "nl", "be", "at", "pl", "se", "ie", "pt", "fi", "dk",
    "cz", "gr", "ro", "hu", "bg", "hr", "sk", "si", "lt", "lv", "ee", "lu",
}
# .com 只能对这些以美国站为主的平台推断为 US，避免把全球站错判成美国
_US_COM_PLATFORMS = {"Amazon", "eBay", "Walmart", "Temu", "Etsy", "Shopify"}


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def _canonical_market(value: Any) -> str:
    key = _norm(value)
    return _MARKET_ALIASES.get(key, key)


def infer_market(url: str, platform: str = "") -> str:
    """从商品链接域名推断市场；无法判断时返回空串（规则的市场条件将不命中）。"""
    host = (urlsplit(str(url or "")).hostname or "").lower()
    if not host:
        return ""
    tld = host.rsplit(".", 1)[-1]
    if tld == "uk":
        return "UK"
    if tld == "jp":
        return "JP"
    if tld in _EU_TLDS:
        return "EU"
    if tld in ("ca", "au", "mx", "br", "in"):
        return tld.upper()
    if tld == "com" and platform in _US_COM_PLATFORMS:
        return "US"
    return ""


def rule_matches(rule: dict, context: dict) -> bool:
    """判断规则是否适用于给定上下文。条件为空表示不限制（通用规则）。"""
    platforms = [_norm(p) for p in (rule.get("platforms") or [])]
    if platforms:
        if _norm(context.get("platform")) not in platforms:
            return False
    markets = {_canonical_market(m) for m in (rule.get("markets") or []) if _canonical_market(m)}
    if markets:
        market = _canonical_market(context.get("market"))
        if not market or market not in markets:
            return False
    categories = [_norm(c) for c in (rule.get("categories") or [])]
    if categories:
        haystack = " ".join(
            _norm(context.get(k)) for k in ("target", "keyword", "productName")
        )
        if not any(c and c in haystack for c in categories):
            return False
    languages = [_norm(l) for l in (rule.get("languages") or [])]
    if languages:
        lang = _norm(context.get("language"))
        if not lang or lang not in languages:
            return False
    return True


def resolve_rules(owner_id: int, context: dict) -> dict:
    """解析属主全部启用规则，返回匹配结果与合并后的知识库/提示配置。"""
    all_rules = db.list_rules(owner_id)
    enabled = [r for r in all_rules if r.get("enabled")]
    if not enabled:
        return {"status": "no_rules", "reason": "未配置任何 LLM 输入规则，使用默认配置。",
                "matched": [], "kb_ids": [], "prompt_hint": ""}
    matched = [r for r in enabled if rule_matches(r, context)]
    if not matched:
        return {"status": "no_applicable_rule",
                "reason": "没有规则适用于当前平台/市场/品类/语言，使用默认配置。",
                "matched": [], "kb_ids": [], "prompt_hint": ""}
    kb_ids: list[str] = []
    for r in matched:
        for kid in r.get("kbIds") or []:
            if kid not in kb_ids:
                kb_ids.append(kid)
    hints = []
    for r in matched[:_MAX_HINTS]:
        hint = (r.get("promptHint") or "").strip()
        if hint:
            hints.append(f"【{r['name']}】{hint[:_HINT_CHARS]}")
    return {
        "status": "matched",
        "reason": "",
        "matched": [
            {"id": r["id"], "name": r["name"], "version": r.get("version", 1)}
            for r in matched
        ],
        "kb_ids": kb_ids,
        "prompt_hint": "\n".join(hints),
    }


def attach_to_task(task: dict, settings: dict, context: dict) -> dict:
    """在任务创建时解析规则并写入快照；命中时向 settings 注入知识库与提示。"""
    resolved = resolve_rules(task.get("ownerId"), context)
    task["llmRules"] = {
        "status": resolved["status"],
        "reason": resolved["reason"],
        "matched": resolved["matched"],
        "context": {k: v for k, v in context.items() if v},
    }
    if resolved["status"] == "matched":
        if resolved["kb_ids"]:
            settings["_kbIds"] = resolved["kb_ids"]
        if resolved["prompt_hint"]:
            settings["_promptHint"] = resolved["prompt_hint"]
    return resolved
