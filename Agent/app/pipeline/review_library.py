"""复核库：按平台沉淀人工复核结论，整合为审查提示词并回流扫描。

- 归纳库（induction）：每条复核结论一条原始记录，按 finding 去重（重新复核覆盖原记录）。
- 优化库（optimization）：每 10 条归纳记录由文本模型整合为一条不超过 100 字的提示词；
  整合成功后删除对应归纳记录。每个平台的优化库最多 50 条。
- 审查初期按平台注入两库内容（见 pipeline/llm.py 的 review_library_block）。
"""
from __future__ import annotations

import logging

import httpx

from .. import db
from . import llm

log = logging.getLogger("review-library")

BATCH = 10                # 每积累多少条归纳记录自动整合一次
MAX_OPTIMIZATION = 50     # 每个平台优化库条数上限
MAX_PROMPT_CHARS = 100    # 整合后的提示词最长字数

_STATUS_CN = {
    "confirmed": "确认风险",
    "dismissed": "误报",
    "needs_evidence": "需补充证据",
    "uncertain": "暂无法判断",
    "fixed": "已处理",
}

KINDS = ("induction", "optimization")


class LibraryError(Exception):
    """可预期的复核库错误：库满 / 模型未配置 / 调用失败等。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _entry_content(finding: dict, review: dict) -> str:
    """把一条复核结论压成一行提示词素材：结论 + 命中词/类别 + 理由。"""
    status = _STATUS_CN.get(str(review.get("status") or ""), str(review.get("status") or ""))
    match = str(finding.get("match") or finding.get("title") or "").strip()
    category = str(finding.get("category") or "").strip()
    detail = str(review.get("conclusion") or review.get("note") or "").strip()
    parts = [f"[{status}]"]
    if match:
        parts.append(f"命中词「{match[:60]}」")
    if category:
        parts.append(f"类别 {category[:40]}")
    if detail:
        parts.append(f"理由：{detail[:200]}")
    if len(parts) == 1:
        parts.append(f"问题「{str(finding.get('title') or '')[:60]}」")
    return "；".join(parts)


def record_review(finding_id: str, owner_id: str, review: dict) -> dict:
    """复核提交后写入归纳库；达到 10 条时自动尝试整合。绝不影响复核本身的保存。"""
    try:
        if review.get("status") == "pending":
            # 重新打开视为撤销结论，同步移除归纳记录
            db.delete_induction_by_source(owner_id, finding_id)
            return {"recorded": False, "reason": "reopened"}
        finding = db.find_finding(finding_id)
        task = db.get_task(str(review.get("taskId") or ""))
        platform = str((task or {}).get("platform") or "").strip()
        if not finding or not platform:
            return {"recorded": False, "reason": "platform_missing"}
        entry = db.upsert_induction_entry(owner_id, platform, finding_id, _entry_content(finding, review), {
            "status": review.get("status"), "category": finding.get("category"),
            "match": finding.get("match"), "severity": finding.get("severity"),
            "taskId": review.get("taskId"), "updatedAt": review.get("updatedAt"),
        })
        count = db.count_review_library(owner_id, platform, "induction")
        result = {"recorded": True, "entryId": entry["id"], "platform": platform, "inductionCount": count}
        if count >= BATCH:
            try:
                result["consolidation"] = consolidate(owner_id, platform)
            except LibraryError as exc:
                result["consolidation"] = {"status": exc.code, "message": exc.message}
            except Exception as exc:  # noqa: BLE001 — 整合失败不回滚复核
                log.warning("review library consolidation skipped: %s", exc)
                result["consolidation"] = {"status": "error", "message": "整合失败，归纳库保持不变。"}
        return result
    except Exception as exc:  # noqa: BLE001 — 复核库是增强能力，绝不阻断复核保存
        log.warning("review library record skipped: %s", exc)
        return {"recorded": False, "reason": "error"}


def consolidate(owner_id: str, platform: str) -> dict:
    """把最旧的 10 条归纳记录整合成 1 条优化提示词（手动/自动共用）。"""
    entries = db.oldest_induction_entries(owner_id, platform, BATCH)
    if not entries:
        raise LibraryError("no_entries", "归纳库没有可整合的条目。")
    opt_count = db.count_review_library(owner_id, platform, "optimization")
    if opt_count >= MAX_OPTIMIZATION:
        raise LibraryError("full", f"优化库已满（{MAX_OPTIMIZATION} 条），请先删除不必要的条目。")
    settings = db.get_settings(owner_id)
    if not llm.llm_configured(settings):
        raise LibraryError("llm_not_configured", "未配置文本模型，无法整合归纳库。")
    prompt = _merge_with_llm(entries, platform, settings)
    entry = db.add_optimization_entry(owner_id, platform, prompt, {
        "sourceCount": len(entries), "mergedAt": db.now_ms(),
    })
    db.delete_review_library_entries([e["id"] for e in entries])
    return {
        "status": "consolidated", "entry": entry, "consumed": len(entries),
        "optimizationCount": opt_count + 1, "message": f"已整合 {len(entries)} 条归纳记录。",
    }


def _merge_with_llm(entries: list[dict], platform: str, settings: dict) -> str:
    system = (
        "你是跨境电商合规审查的提示词整合器。把多条人工复核结论归纳为一条对后续 AI 审查有指导性的提示词："
        "明确哪些相似命中应判为误报、哪些情况应重点关注。输出语言与条目一致；"
        f"只输出提示词本身，不超过 {MAX_PROMPT_CHARS} 个字符，不要编号、引号或任何解释。"
    )
    lines = "\n".join(f"{i + 1}. {e['content']}" for i, e in enumerate(entries))
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": f"平台：{platform}\n人工复核条目：\n{lines}"},
    ]
    try:
        raw = llm.chat(messages, settings, max_tokens=1024, source="review-library")
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        log.warning("review library merge failed: %s: %s", type(exc).__name__, exc)
        raise LibraryError("llm_failed", "文本模型调用失败，归纳库保持不变，可稍后重试。") from exc
    prompt = _clean_prompt(raw)
    if not prompt:
        raise LibraryError("empty", "模型未返回可用提示词，归纳库保持不变。")
    return prompt


def _clean_prompt(raw: str) -> str:
    """去掉模型常见的包装（引号/编号/列表符），压成一行并截到 100 字。"""
    text = " ".join(str(raw or "").split()).strip("`\"'“”‘’「」[]【】 ")
    text = text.lstrip("-•*0123456789.、) ").strip()
    return text[:MAX_PROMPT_CHARS]


def entries(owner_id: str, platform: str, kind: str, limit: int = 200) -> list[dict]:
    if kind not in KINDS:
        raise LibraryError("bad_kind", "kind must be induction or optimization")
    return db.list_review_library(owner_id, platform=platform, kind=kind, limit=limit)


def summary(owner_id: str) -> dict:
    return db.review_library_summary(owner_id)


def delete_entry(entry_id: str, owner_id: str) -> bool:
    return db.delete_review_library_entry(entry_id, owner_id)
