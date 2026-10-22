"""LLM 输入规则：按平台/市场/品类/语言匹配用户自定义规则，向扫描注入知识库与审查侧重。

规则在任务创建时解析并快照到 task["llmRules"]，之后修改规则不影响历史任务的可追溯性。
命中规则时通过 settings["_kbIds"] / settings["_promptHint"] 透传给 LLM 流水线。
"""
from __future__ import annotations

from typing import Any

from .. import db

_MAX_HINTS = 3
_HINT_CHARS = 500


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def rule_matches(rule: dict, context: dict) -> bool:
    """判断规则是否适用于给定上下文。条件为空表示不限制（通用规则）。"""
    platforms = [_norm(p) for p in (rule.get("platforms") or [])]
    if platforms:
        if _norm(context.get("platform")) not in platforms:
            return False
    markets = [_norm(m) for m in (rule.get("markets") or [])]
    if markets:
        platform = _norm(context.get("platform"))
        haystack = " ".join(
            _norm(context.get(k)) for k in ("target", "keyword", "productName")
        )
        if platform not in markets and not any(m and m in haystack for m in markets):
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
