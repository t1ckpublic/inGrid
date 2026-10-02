"""合规改写：LLM 改写优先，未配置时走确定性规则改写（移除命中片段）。

确定性改写不"编造"新文案——只删除/替换违规片段，并逐条说明改了什么，
保证零接入路径下 Report Detail 的 AI 审核修改意见依然可用、可信。
"""
from __future__ import annotations

import re
from typing import Any

from . import llm


def _strip_matches(text: str, matches: list[str]) -> tuple[str, list[str]]:
    """从文本中删除命中片段（拉丁词用词边界，中文直接匹配；先长后短避免截断），返回 (清理后文本, 实际删除的片段)。"""
    removed: list[str] = []
    out = text
    for m in sorted(matches, key=len, reverse=True):
        if not m or len(m) > 80:
            continue
        if re.search(r"[一-鿿]", m):
            pat = re.compile(re.escape(m), re.I)
        else:
            pat = re.compile(r"(?<![\w])" + re.escape(m) + r"(?![\w])", re.I)
        if pat.search(out):
            out = pat.sub("", out)
            removed.append(m)
    out = re.sub(r"\s{2,}", " ", out)
    out = re.sub(r"\s+([,.;:!?])", r"\1", out).strip(" ,;-–—|")
    return out, removed


def _rule_rewrite(data: dict, findings: list[dict]) -> dict[str, Any]:
    """确定性改写：删除所有命中片段。"""
    matches = []
    for f in findings:
        if f.get("ownBrand"):
            continue  # 自有品牌词不需要删除
        if f.get("match"):
            matches.append(str(f["match"]))
    matches = list(dict.fromkeys(matches))  # 去重保序

    title, removed_t = _strip_matches(str(data.get("name") or ""), matches)
    bullets = []
    removed_b: list[str] = []
    for bullet in data.get("bullets") or []:
        cleaned, removed = _strip_matches(str(bullet), matches)
        removed_b.extend(removed)
        if cleaned and len(cleaned) >= 4:
            bullets.append(cleaned)
    description, removed_d = _strip_matches(str(data.get("description") or ""), matches)

    removed_all = list(dict.fromkeys(removed_t + removed_b + removed_d))
    categories = list(dict.fromkeys(f.get("category", "") for f in findings if f.get("match") and not f.get("ownBrand")))
    notes = []
    if removed_all:
        notes.append(f"共删除 {len(removed_all)} 处违规/高风险表述：" + "、".join(f"“{m}”" for m in removed_all[:12]))
    if categories:
        notes.append("涉及风险类别：" + "、".join(c for c in categories[:6] if c))
    notes.append("规则改写仅删除违规片段，未补写新文案；配置 LLM 后可获得保留卖点的完整合规改写。")

    return {
        "title": title,
        "bullets": bullets,
        "description": description,
        "notes": notes,
        "engine": "rules",
    }


def build_rewrite(data: dict, findings: list[dict], platform: str, settings: dict) -> dict[str, Any]:
    """生成 AI 审核修改意见：LLM 优先，规则兜底。"""
    llm_out = llm.rewrite_listing(data, findings, platform, settings)
    if llm_out and (llm_out.get("title") or llm_out.get("bullets") or llm_out.get("description")):
        llm_out["engine"] = "llm"
        return llm_out
    return _rule_rewrite(data, findings)
