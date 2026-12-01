"""人工确认（HITL）：ask_user / confirm 级写操作挂起。"""

from __future__ import annotations

from threading import Lock
from typing import Any

from weknora.agent.config import ACCESS_LEVEL_CONFIRM, ACCESS_LEVEL_READ_ONLY
from weknora.services.util import new_id

_LOCK = Lock()
_PROMPTS: dict[str, dict[str, Any]] = {}


class PromptStore:
    """进程内 pending prompt；也可桥接 DB。"""

    def create(self, payload: dict[str, Any]) -> dict[str, Any]:
        pending_id = payload.get("pending_id") or new_id()
        row = {**payload, "pending_id": pending_id, "status": "pending"}
        with _LOCK:
            _PROMPTS[pending_id] = row
        return row

    def get(self, pending_id: str) -> dict[str, Any] | None:
        with _LOCK:
            return dict(_PROMPTS[pending_id]) if pending_id in _PROMPTS else None

    def resolve(self, pending_id: str, *, kind: str, response: dict[str, Any]) -> dict[str, Any]:
        with _LOCK:
            row = _PROMPTS.get(pending_id)
            if row is None:
                raise KeyError("prompt not found")
            row["status"] = "resolved"
            row["kind"] = kind or row.get("kind")
            row["response"] = response
            _PROMPTS[pending_id] = row
            return dict(row)

    def list_pending(self) -> list[dict[str, Any]]:
        with _LOCK:
            return [dict(v) for v in _PROMPTS.values() if v.get("status") == "pending"]


_DEFAULT_STORE = PromptStore()


def get_prompt_store() -> PromptStore:
    return _DEFAULT_STORE


def reset_prompts_for_tests() -> None:
    with _LOCK:
        _PROMPTS.clear()


def needs_confirmation(access_level: str, tool_name: str, *, is_write: bool = False) -> bool:
    """read_only 拒绝写；confirm 对写/ask_user 挂起。"""
    if access_level == ACCESS_LEVEL_READ_ONLY and is_write:
        return True
    if access_level == ACCESS_LEVEL_CONFIRM and (is_write or tool_name == "ask_user"):
        return True
    return tool_name == "ask_user"


def create_pending_for_tool(
    *,
    tool_name: str,
    tool_call_id: str,
    arguments: dict[str, Any],
    access_level: str,
    question: str = "",
    store: PromptStore | None = None,
) -> dict[str, Any]:
    store = store or get_prompt_store()
    kind = "ask_user" if tool_name == "ask_user" else "tool_approval"
    pending_id = new_id()
    card = {
        "pending_id": pending_id,
        "kind": kind,
        "tool_name": tool_name,
        "tool_call_id": tool_call_id,
        "arguments": arguments,
        "question": question or f"确认执行工具 {tool_name}？",
        "access_level": access_level,
        "status": "pending",
    }
    store.create(card)
    return card
