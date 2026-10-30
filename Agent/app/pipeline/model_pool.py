"""多模型池：同类型多配置的轮询与故障转移（Improvement.md §6）。

- 顺序：启用中的配置按 (priority 升序, 保存顺序) 排列；
- 熔断：连续 MAX_FAILS 次失败即进入冷却期，冷却内降到队尾不再优先尝试；
- 半开：冷却到期自动恢复参与轮询；用户也可在 UI 手动恢复；
- 运行时状态只保存在进程内存中，重启即清零——绝不落库，避免陈旧状态误导排查。
"""
from __future__ import annotations

import threading
import time
from typing import Any

MAX_FAILS = 3
COOLDOWN_SECS = 60.0

_lock = threading.Lock()
_state: dict[str, dict] = {}


def _entry(pid: str, now: float) -> dict:
    """读取（必要时创建）某配置的运行时状态；调用方须持有 _lock。"""
    entry = _state.get(pid)
    if entry is None:
        entry = {"fails": 0, "tripped": False, "cooldown_until": 0.0, "last_error": ""}
        _state[pid] = entry
    if entry["tripped"] and entry["cooldown_until"] and now >= entry["cooldown_until"]:
        # 冷却到期 → 半开：清空失败计数，允许重新参与轮询
        entry.update(fails=0, tripped=False, cooldown_until=0.0)
    return entry


def _flat(section: str, profile: dict) -> dict:
    """把 profile 展开为消费方可直接使用的扁平配置（与 db._apply_active_profile 同构）。"""
    return {
        "profileId": profile.get("id"),
        "provider": profile.get("provider") or "",
        "apiKey": profile.get("apiKey") or "",
        "baseUrl": profile.get("baseUrl") or "",
        "model": profile.get("model") or "",
        "timeout": profile.get("timeout"),
        "retries": profile.get("retries"),
    }


def _profiles(settings: dict, section: str) -> list[dict]:
    profiles = (settings.get("llmProfiles") or {}).get(section) if isinstance(settings, dict) else None
    return [p for p in profiles if isinstance(p, dict) and p.get("id")] if isinstance(profiles, list) else []


def candidates(settings: dict, section: str = "llm") -> list[dict]:
    """返回本次调用应依次尝试的配置列表（顺序即故障转移顺序）。

    池关闭（默认）时只返回当前激活配置，行为与改造前完全一致。
    """
    profiles = _profiles(settings, section)
    pool_enabled = bool(((settings or {}).get("modelPool") or {}).get("enabled"))
    if profiles and pool_enabled:
        enabled = [p for p in profiles if p.get("enabled", True)] or profiles
        now = time.monotonic()
        with _lock:
            ranked = sorted(
                enumerate(enabled),
                key=lambda it: (1 if _entry(it[1]["id"], now)["tripped"] else 0,
                                int(it[1].get("priority") or 0), it[0]),
            )
        return [_flat(section, p) for _, p in ranked]
    cfg = (settings or {}).get(section) or (settings or {}).get("llm") or {}
    return [dict(cfg)]


def report_success(profile_id: str | None) -> None:
    if not profile_id:
        return
    with _lock:
        _entry(profile_id, time.monotonic()).update(
            fails=0, tripped=False, cooldown_until=0.0, last_error=""
        )


def report_failure(profile_id: str | None, message: str = "") -> None:
    if not profile_id:
        return
    now = time.monotonic()
    with _lock:
        entry = _entry(profile_id, now)
        entry["fails"] += 1
        entry["last_error"] = str(message)[:200]
        if entry["fails"] >= MAX_FAILS:
            entry["tripped"] = True
            entry["cooldown_until"] = now + COOLDOWN_SECS


def status(settings: dict) -> dict[str, Any]:
    """给 UI 的池状态快照：每段每条配置的健康度。"""
    now = time.monotonic()
    out: dict[str, Any] = {"enabled": bool(((settings or {}).get("modelPool") or {}).get("enabled"))}
    with _lock:
        for section in ("llm", "vision", "ocr"):
            items = []
            for profile in _profiles(settings, section):
                entry = _entry(profile["id"], now)
                items.append({
                    "id": profile["id"],
                    "name": profile.get("name") or "",
                    "enabled": bool(profile.get("enabled", True)),
                    "priority": int(profile.get("priority") or 0),
                    "tripped": entry["tripped"],
                    "fails": entry["fails"],
                    "cooldownRemaining": (int(entry["cooldown_until"] - now)
                                          if entry["tripped"] and entry["cooldown_until"] > now else 0),
                    "lastError": entry["last_error"],
                })
            out[section] = items
    return out


def reset(profile_ids: list[str] | None = None) -> None:
    """手动恢复：清空给定配置的熔断/冷却/失败计数；不传则清空全部。"""
    with _lock:
        if profile_ids is None:
            _state.clear()
            return
        for pid in profile_ids:
            _state.pop(pid, None)
