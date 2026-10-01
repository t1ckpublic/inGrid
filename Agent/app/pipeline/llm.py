"""LLM 客户端（OpenAI 兼容协议）+ RAG 增强审查。

未配置 apiKey 时所有函数优雅降级，系统仅靠内置规则引擎运行。
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

import httpx

from . import rag

_SYSTEM = (
    "你是跨境电商内容合规审查专家。依据给定的法规知识片段，审查用户提交的电商文案"
    "（可能含中文、英文、日文、德文等多语种），识别知识产权侵权、广告法违禁、"
    "平台政策违规、跨境法规风险四类问题。"
    "只输出 JSON，不要输出任何其他文字。JSON 格式：\n"
    '{"issues":[{"location":"问题所在位置（引用原文片段）","severity":"HIGH|MEDIUM|LOW|INFO",'
    '"category":"IP / Trademark|Restricted claims|Platform policy|Misleading pricing|'
    'Certification|Import restrictions|Sensitive content|Labeling|Sensitive words",'
    '"problem":"问题说明（中文）","recommendation":"整改建议（中文）",'
    '"regulation":"相关法规或平台规则"}]}\n'
    "severity 定义：HIGH=直接违规（下架/封号/诉讼风险）；MEDIUM=违反政策或广告法；"
    "LOW=潜在风险建议优化；INFO=最佳实践提示。没有问题则返回 {\"issues\":[]}。"
)

_SEVERITY_MAP = {"HIGH": "High", "MEDIUM": "Medium", "LOW": "Low", "INFO": "Info"}


def llm_configured(settings: dict) -> bool:
    llm = settings.get("llm", {})
    return bool(llm.get("apiKey") and llm.get("baseUrl"))


def _endpoint(settings: dict, path: str) -> str:
    base = (settings.get("llm", {}).get("baseUrl") or "").rstrip("/")
    return f"{base}{path}"


def chat(messages: list[dict], settings: dict, timeout: float = 60.0) -> str:
    """调用 OpenAI 兼容 chat completions，返回文本内容。"""
    llm = settings.get("llm", {})
    headers = {"Authorization": f"Bearer {llm.get('apiKey', '')}"}
    payload = {
        "model": llm.get("model") or "gpt-4o-mini",
        "messages": messages,
        "temperature": 0.1,
    }
    with httpx.Client(timeout=timeout) as client:
        resp = client.post(_endpoint(settings, "/chat/completions"), json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()
    return data["choices"][0]["message"]["content"]


def test_connection(settings: dict) -> dict[str, Any]:
    """真实探测 LLM 端点（GET /models），返回 {ok, latencyMs, message}。"""
    if not llm_configured(settings):
        return {"ok": False, "latencyMs": 0, "message": "No LLM apiKey/baseUrl configured"}
    llm = settings.get("llm", {})
    headers = {"Authorization": f"Bearer {llm.get('apiKey', '')}"}
    started = time.monotonic()
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(_endpoint(settings, "/models"), headers=headers)
        latency = int((time.monotonic() - started) * 1000)
        if resp.status_code < 400:
            return {"ok": True, "latencyMs": latency, "message": "Connection established"}
        return {"ok": False, "latencyMs": latency, "message": f"HTTP {resp.status_code} from provider"}
    except httpx.HTTPError as exc:
        latency = int((time.monotonic() - started) * 1000)
        return {"ok": False, "latencyMs": latency, "message": f"{type(exc).__name__}: {exc}"}


def _extract_json(text: str) -> dict | None:
    """从 LLM 输出中容错提取 JSON 对象。"""
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


def llm_review(texts: dict[str, str], platform: str, settings: dict, make_id) -> list[dict[str, Any]]:
    """RAG 检索 + LLM 审查，返回 findings；失败时返回空列表（调用方回退规则引擎）。"""
    if not llm_configured(settings):
        return []

    joined = "\n\n".join(f"【{src}】\n{txt}" for src, txt in texts.items() if txt and txt.strip())
    if not joined.strip():
        return []
    joined = joined[:6000]

    chunks = rag.retrieve(joined[:2000], k=6)
    knowledge = "\n\n".join(
        f"[{c['source']} · {c['heading']}]\n{c['text']}" for c in chunks
    ) or "（知识库无相关片段，按通用合规知识审查）"

    messages = [
        {"role": "system", "content": _SYSTEM + "\n\n【法规知识片段】\n" + knowledge},
        {"role": "user", "content": f"目标平台：{platform or 'Amazon（默认美国站）'}\n\n【待审查文案】\n{joined}"},
    ]
    try:
        raw = chat(messages, settings)
    except (httpx.HTTPError, KeyError, json.JSONDecodeError):
        return []

    parsed = _extract_json(raw)
    if not parsed or not isinstance(parsed.get("issues"), list):
        return []

    findings: list[dict[str, Any]] = []
    for issue in parsed["issues"][:20]:
        if not isinstance(issue, dict):
            continue
        sev = _SEVERITY_MAP.get(str(issue.get("severity", "")).upper())
        if not sev:
            continue
        findings.append({
            "id": make_id(),
            "severity": sev,
            "category": str(issue.get("category") or "Sensitive words"),
            "title": str(issue.get("problem") or "LLM 审查发现")[:80],
            "description": str(issue.get("problem") or ""),
            "evidence": str(issue.get("location") or ""),
            "source": "llm",
            "regulation": str(issue.get("regulation") or "见法规知识库"),
            "recommendation": str(issue.get("recommendation") or ""),
            "status": "Open",
        })
    return findings
