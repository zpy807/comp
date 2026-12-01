"""挂起快照：保存后供 HITL 真正续跑。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from threading import Lock
from typing import Any

from weknora.agent.types import AgentStep, CustomAgentConfig


@dataclass
class PendingCall:
    """被打断轮次中的一次工具调用。"""

    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "arguments": self.arguments}

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> PendingCall:
        data = data or {}
        return cls(
            id=str(data.get("id") or ""),
            name=str(data.get("name") or ""),
            arguments=dict(data.get("arguments") or {}),
        )


@dataclass
class RunSnapshot:
    """续跑所需的最小状态。"""

    version: int = 1
    query: str = ""
    messages: list[dict[str, Any]] = field(default_factory=list)
    completed_steps: list[dict[str, Any]] = field(default_factory=list)
    knowledge_refs: list[dict[str, Any]] = field(default_factory=list)
    current_round: int = 0
    pending_calls: list[PendingCall] = field(default_factory=list)
    blocked_index: int = 0
    pending_id: str = ""
    tool_call_id: str = ""
    tool_name: str = ""
    kind: str = "ask_user"  # ask_user | tool_approval
    assistant_message_id: str = ""
    session_id: str = ""
    request_id: str = ""
    config: dict[str, Any] = field(default_factory=dict)
    knowledge_base_ids: list[str] = field(default_factory=list)
    knowledge_ids: list[str] = field(default_factory=list)
    thought: str = ""
    done_results: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "query": self.query,
            "messages": list(self.messages),
            "completed_steps": list(self.completed_steps),
            "knowledge_refs": list(self.knowledge_refs),
            "current_round": self.current_round,
            "pending_calls": [c.to_dict() for c in self.pending_calls],
            "blocked_index": self.blocked_index,
            "pending_id": self.pending_id,
            "tool_call_id": self.tool_call_id,
            "tool_name": self.tool_name,
            "kind": self.kind,
            "assistant_message_id": self.assistant_message_id,
            "session_id": self.session_id,
            "request_id": self.request_id,
            "config": dict(self.config),
            "knowledge_base_ids": list(self.knowledge_base_ids),
            "knowledge_ids": list(self.knowledge_ids),
            "thought": self.thought,
            "done_results": list(self.done_results),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> RunSnapshot:
        data = data or {}
        calls = [PendingCall.from_dict(c) for c in (data.get("pending_calls") or [])]
        return cls(
            version=int(data.get("version") or 1),
            query=str(data.get("query") or ""),
            messages=list(data.get("messages") or []),
            completed_steps=list(data.get("completed_steps") or []),
            knowledge_refs=list(data.get("knowledge_refs") or []),
            current_round=int(data.get("current_round") or 0),
            pending_calls=calls,
            blocked_index=int(data.get("blocked_index") or 0),
            pending_id=str(data.get("pending_id") or ""),
            tool_call_id=str(data.get("tool_call_id") or ""),
            tool_name=str(data.get("tool_name") or ""),
            kind=str(data.get("kind") or "ask_user"),
            assistant_message_id=str(data.get("assistant_message_id") or ""),
            session_id=str(data.get("session_id") or ""),
            request_id=str(data.get("request_id") or ""),
            config=dict(data.get("config") or {}),
            knowledge_base_ids=list(data.get("knowledge_base_ids") or []),
            knowledge_ids=list(data.get("knowledge_ids") or []),
            thought=str(data.get("thought") or ""),
            done_results=list(data.get("done_results") or []),
        )

    def config_obj(self) -> CustomAgentConfig:
        return CustomAgentConfig.from_dict(self.config).ensure_defaults()


class CheckpointStore:
    """进程内快照：按 pending_id / (session, message) 索引。"""

    def __init__(self) -> None:
        self._lock = Lock()
        self._by_pending: dict[str, RunSnapshot] = {}
        self._by_message: dict[str, str] = {}  # session:message -> pending_id

    @staticmethod
    def _msg_key(session_id: str, message_id: str) -> str:
        return f"{session_id}:{message_id}"

    def save(self, snapshot: RunSnapshot) -> RunSnapshot:
        with self._lock:
            self._by_pending[snapshot.pending_id] = snapshot
            if snapshot.session_id and snapshot.assistant_message_id:
                self._by_message[
                    self._msg_key(snapshot.session_id, snapshot.assistant_message_id)
                ] = snapshot.pending_id
        return snapshot

    def get(self, pending_id: str) -> RunSnapshot | None:
        with self._lock:
            snap = self._by_pending.get(pending_id)
            return RunSnapshot.from_dict(snap.to_dict()) if snap else None

    def get_by_message(self, session_id: str, message_id: str) -> RunSnapshot | None:
        with self._lock:
            pid = self._by_message.get(self._msg_key(session_id, message_id))
            if not pid:
                return None
            snap = self._by_pending.get(pid)
            return RunSnapshot.from_dict(snap.to_dict()) if snap else None

    def pop(self, pending_id: str) -> RunSnapshot | None:
        with self._lock:
            snap = self._by_pending.pop(pending_id, None)
            if snap is None:
                return None
            key = self._msg_key(snap.session_id, snap.assistant_message_id)
            if self._by_message.get(key) == pending_id:
                self._by_message.pop(key, None)
            return snap

    def clear(self) -> None:
        with self._lock:
            self._by_pending.clear()
            self._by_message.clear()


_STORE = CheckpointStore()


def get_checkpoint_store() -> CheckpointStore:
    return _STORE


def reset_checkpoints_for_tests() -> None:
    _STORE.clear()


def steps_to_dicts(steps: list[AgentStep]) -> list[dict[str, Any]]:
    return [s.to_dict() for s in steps]


__all__ = [
    "PendingCall",
    "RunSnapshot",
    "CheckpointStore",
    "get_checkpoint_store",
    "reset_checkpoints_for_tests",
    "steps_to_dicts",
    "asdict",
]
