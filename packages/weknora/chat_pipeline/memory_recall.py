"""对照 chat_pipeline/memory_recall.go。"""

from __future__ import annotations

from typing import Any, Callable, Protocol

from weknora.chat_pipeline.errors import PluginError
from weknora.chat_pipeline.types import ChatManage, EventType
from weknora.types.memory import used_memories_from_items


class _MemoryRecallService(Protocol):
    def Recall(self, query: str, **kwargs: Any) -> Any: ...


def emit_memory_recalled(chat: ChatManage, used: list[Any] | None) -> None:
    """对照 emitMemoryRecalled：把本轮用到的记忆发给前端；失败不打断回答。"""
    bus = chat.event_bus
    if bus is None or not used:
        return
    try:
        bus.emit(
            "memory_recalled",
            content="",
            done=False,
            data={"memories": used},
        )
    except Exception:
        # 官方：best effort，emit 失败只打日志
        pass


class PluginMemoryRecall:
    def __init__(self, memory_service: _MemoryRecallService | None = None):
        self.memory_service = memory_service

    def activation_events(self) -> list[str]:
        return [EventType.MEMORY_RECALL]

    def on_event(
        self,
        event_type: str,
        chat: ChatManage,
        next_fn: Callable[[], PluginError | None],
        *,
        session: Any = None,
        retrieve: Any = None,
    ) -> PluginError | None:
        _ = event_type, retrieve
        from weknora.types.memory import memory_allowed_for_agent

        # 官方：智能体显式关闭记忆时跳过召回
        if not memory_allowed_for_agent():
            return next_fn()

        svc = self.memory_service
        if svc is None:
            if session is None:
                return next_fn()
            try:
                from weknora.services.memory import MemoryService

                svc = MemoryService(session)
            except Exception:
                return next_fn()

        try:
            recall = svc.Recall(chat.query or "")
        except Exception:
            return next_fn()

        if isinstance(recall, dict):
            prompt = str(recall.get("prompt") or "").strip()
            items = list(recall.get("items") or [])
            used = list(recall.get("used") or [])
            if not used and items:
                used = used_memories_from_items(items)
        else:
            prompt = str(getattr(recall, "prompt", "") or "").strip()
            items = list(getattr(recall, "items", None) or [])
            used = used_memories_from_items(
                [
                    {
                        "id": getattr(it, "id", "") if not isinstance(it, dict) else it.get("id"),
                        "kind": getattr(it, "kind", "") if not isinstance(it, dict) else it.get("kind"),
                        "content": getattr(it, "content", "")
                        if not isinstance(it, dict)
                        else it.get("content"),
                    }
                    for it in items
                    if it
                ]
            )

        if not prompt:
            return next_fn()

        chat.memory_prompt = prompt
        chat.used_memories = used
        emit_memory_recalled(chat, chat.used_memories)
        return next_fn()
