"""SSE 事件形态：对齐前端 useChatStreamHandler 的 response_type。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator
from uuid import uuid4


def _eid(prefix: str = "e") -> str:
    return f"{prefix}-{uuid4().hex[:10]}"


def event(
    response_type: str,
    *,
    req_id: str = "",
    content: str = "",
    done: bool = False,
    data: dict[str, Any] | None = None,
    assistant_message_id: str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": req_id or _eid("req"),
        "response_type": response_type,
        "content": content,
        "done": done,
        "data": data or {},
    }
    if assistant_message_id:
        payload["assistant_message_id"] = assistant_message_id
    payload.update(extra)
    return payload


def sse_line(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def iter_answer_chunks(
    req_id: str,
    answer: str,
    *,
    event_id: str | None = None,
    refs: list | None = None,
    assistant_message_id: str | None = None,
) -> Iterator[dict[str, Any]]:
    eid = event_id or _eid("ans")
    step = max(40, len(answer) // 8 or 1)
    for i in range(0, max(len(answer), 1), step):
        chunk = answer[i : i + step] if answer else ""
        if not answer and i > 0:
            break
        yield event(
            "answer",
            req_id=req_id,
            content=chunk,
            done=False,
            data={"event_id": eid},
            assistant_message_id=assistant_message_id,
        )
        if not answer:
            break
    yield event(
        "answer",
        req_id=req_id,
        content="",
        done=True,
        data={"event_id": eid, "knowledge_references": refs or []},
        assistant_message_id=assistant_message_id,
    )


def complete_event(
    req_id: str,
    *,
    assistant_message_id: str | None = None,
    answer: str = "",
    refs: list | None = None,
    agent_steps: list | None = None,
) -> dict[str, Any]:
    return event(
        "complete",
        req_id=req_id,
        done=True,
        assistant_message_id=assistant_message_id,
        data={
            "final_content": answer,
            "knowledge_references": refs or [],
            "agent_steps": agent_steps or [],
        },
    )


@dataclass
class EventBus:
    """收集事件；也可直接转 SSE。"""

    listeners: list[Callable[[dict[str, Any]], None]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    request_id: str = ""
    assistant_message_id: str = ""

    def subscribe(self, fn: Callable[[dict[str, Any]], None]) -> None:
        self.listeners.append(fn)

    def emit(self, response_type: str, *, content: str = "", done: bool = False, data: dict | None = None, **extra: Any) -> dict[str, Any]:
        payload = event(
            response_type,
            req_id=self.request_id,
            content=content,
            done=done,
            data=data,
            assistant_message_id=self.assistant_message_id or None,
            **extra,
        )
        self.events.append(payload)
        for fn in self.listeners:
            fn(payload)
        return payload

    def thought(self, text: str, *, event_id: str | None = None, done: bool = False) -> dict:
        return self.emit("thinking", content=text, done=done, data={"event_id": event_id or _eid("thought")})

    def tool_call(self, *, tool_call_id: str, tool_name: str, arguments: dict | None = None, hint: str = "") -> dict:
        return self.emit(
            "tool_call",
            data={
                "tool_call_id": tool_call_id,
                "tool_name": tool_name,
                "arguments": arguments or {},
                "hint": hint,
            },
        )

    def tool_result(
        self,
        *,
        tool_call_id: str,
        tool_name: str,
        output: str = "",
        success: bool = True,
        error: str = "",
        pending: bool = False,
    ) -> dict:
        return self.emit(
            "tool_result",
            data={
                "tool_call_id": tool_call_id,
                "tool_name": tool_name,
                "output": output,
                "success": success,
                "error": error,
                "pending": pending,
            },
        )

    def agent_prompt_required(self, card: dict[str, Any]) -> dict:
        return self.emit("agent_prompt_required", data=dict(card))

    def tool_approval_required(self, card: dict[str, Any]) -> dict:
        """写工具确认：前端 ToolApprovalCard 认 tool_approval_required。"""
        return self.emit("tool_approval_required", data=dict(card))

    def agent_prompt_resolved(self, *, pending_id: str, answered: bool = True, response: dict | None = None, reason: str = "") -> dict:
        return self.emit(
            "agent_prompt_resolved",
            data={
                "pending_id": pending_id,
                "answered": answered,
                "response": response or {},
                "reason": reason,
            },
        )

    def tool_approval_resolved(
        self,
        *,
        pending_id: str,
        approved: bool,
        reason: str = "",
        scope: str = "once",
    ) -> dict:
        return self.emit(
            "tool_approval_resolved",
            data={
                "pending_id": pending_id,
                "approved": approved,
                "reason": reason,
                "scope": scope,
            },
        )

    def run_suspended(self, *, pending_id: str, expires_at: str = "") -> dict:
        return self.emit(
            "run_suspended",
            data={"pending_id": pending_id, "expires_at": expires_at},
        )

    def run_resumed(self, *, pending_id: str = "") -> dict:
        return self.emit("run_resumed", data={"pending_id": pending_id})

    def collaboration_status(self, payload: dict[str, Any]) -> dict:
        return self.emit("collaboration_status", data=dict(payload))

    def final_answer(self, text: str, *, event_id: str | None = None, done: bool = False, replace: bool = False) -> dict:
        return self.emit(
            "answer",
            content=text,
            done=done,
            data={"event_id": event_id or _eid("ans"), "replace": replace},
        )

    def complete(self, *, final_content: str = "", agent_steps: list | None = None, knowledge_references: list | None = None) -> dict:
        return self.emit(
            "complete",
            done=True,
            data={
                "final_content": final_content,
                "agent_steps": agent_steps or [],
                "knowledge_references": knowledge_references or [],
            },
        )

    def error(self, message: str, *, stage: str = "agent") -> dict:
        return self.emit("error", content=message, data={"stage": stage, "error": message})
