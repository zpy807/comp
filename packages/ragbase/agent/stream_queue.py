"""按助手消息订阅续跑 SSE：双写 MemoryStreamManager，continue-stream 用 offset 轮询。"""

from __future__ import annotations

import queue
import threading
import time
from typing import Any, Iterator

from ragbase.stream import (
    event_dict_to_stream_event,
    get_stream_manager,
    reset_stream_manager_for_tests,
    stream_event_to_dict,
)

_END = object()
_TERMINAL = frozenset({"complete", "error", "session_interrupted"})


class StreamQueue:
    """兼容旧调用：push 同时写入 StreamManager；队列仅作可选唤醒。"""

    def __init__(self, *, session_id: str = "", message_id: str = "") -> None:
        self.session_id = session_id
        self.message_id = message_id
        self._q: queue.Queue[Any] = queue.Queue()
        self._closed = False
        self._lock = threading.Lock()
        self.events: list[dict[str, Any]] = []

    def push(self, event: dict[str, Any]) -> None:
        with self._lock:
            if self._closed:
                return
            self.events.append(event)
            self._q.put(event)
        if self.session_id and self.message_id:
            get_stream_manager().AppendEvent(
                self.session_id,
                self.message_id,
                event_dict_to_stream_event(event),
            )

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._q.put(_END)

    def iter_events(self, *, timeout: float = 60.0) -> Iterator[dict[str, Any]]:
        # 保留旧路径：无 StreamManager 时仍可直接读队列
        from ragbase.agent.continue_stream_coalesce import coalesce_replay_events

        with self._lock:
            initial = list(self.events)
            seen = len(initial)
            closed_at_start = self._closed
        for ev in coalesce_replay_events(initial):
            yield ev
        if closed_at_start:
            return

        heartbeat_every = 10.0
        waited = 0.0
        while True:
            slice_t = min(heartbeat_every, max(0.1, timeout - waited)) if timeout > 0 else heartbeat_every
            try:
                item = self._q.get(timeout=slice_t)
                waited = 0.0
            except queue.Empty:
                waited += slice_t
                if timeout > 0 and waited >= timeout:
                    return
                yield {
                    "id": "",
                    "response_type": "heartbeat",
                    "content": "",
                    "done": False,
                    "data": {},
                }
                continue
            if item is _END:
                with self._lock:
                    rest = list(self.events[seen:])
                for ev in rest:
                    yield ev
                return
            with self._lock:
                if seen >= len(self.events):
                    continue
                nxt = self.events[seen]
                seen += 1
            yield nxt


class ResumeStreamHub:
    """session+message → 队列；也按 pending_id 索引。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_message: dict[str, StreamQueue] = {}
        self._by_pending: dict[str, str] = {}

    @staticmethod
    def _key(session_id: str, message_id: str) -> str:
        return f"{session_id}:{message_id}"

    def create(
        self,
        *,
        session_id: str,
        message_id: str,
        pending_id: str = "",
    ) -> StreamQueue:
        key = self._key(session_id, message_id)
        with self._lock:
            q = StreamQueue(session_id=session_id, message_id=message_id)
            self._by_message[key] = q
            if pending_id:
                self._by_pending[pending_id] = key
            return q

    def get(
        self,
        *,
        session_id: str = "",
        message_id: str = "",
        pending_id: str = "",
    ) -> StreamQueue | None:
        with self._lock:
            if pending_id and pending_id in self._by_pending:
                key = self._by_pending[pending_id]
                return self._by_message.get(key)
            if session_id and message_id:
                return self._by_message.get(self._key(session_id, message_id))
            return None

    def drop(
        self,
        *,
        session_id: str = "",
        message_id: str = "",
        pending_id: str = "",
    ) -> None:
        with self._lock:
            key = ""
            if pending_id and pending_id in self._by_pending:
                key = self._by_pending.pop(pending_id)
            elif session_id and message_id:
                key = self._key(session_id, message_id)
            if key:
                self._by_message.pop(key, None)
                for pid, k in list(self._by_pending.items()):
                    if k == key:
                        self._by_pending.pop(pid, None)

    def clear(self) -> None:
        with self._lock:
            self._by_message.clear()
            self._by_pending.clear()


_HUB = ResumeStreamHub()


def get_resume_hub() -> ResumeStreamHub:
    return _HUB


def reset_resume_hub_for_tests() -> None:
    _HUB.clear()
    reset_stream_manager_for_tests()


def iter_stream_manager_events(
    *,
    session_id: str,
    message_id: str,
    timeout: float = 90.0,
) -> Iterator[dict[str, Any]] | None:
    """对照官方 ContinueStream：先回放 GetEvents(0)，再按 offset 轮询。"""
    from ragbase.agent.continue_stream_coalesce import coalesce_replay_events

    mgr = get_stream_manager()
    events, current_offset = mgr.GetEvents(session_id, message_id, 0)
    if not events:
        return None

    def _gen() -> Iterator[dict[str, Any]]:
        nonlocal current_offset
        initial = [stream_event_to_dict(e) for e in events]
        completed = any(ev.get("response_type") in _TERMINAL for ev in initial)
        for ev in coalesce_replay_events(initial):
            yield ev
        if completed:
            return

        heartbeat_every = 10.0
        poll = 0.1
        since_hb = 0.0
        waited = 0.0
        while True:
            time.sleep(poll)
            waited += poll
            since_hb += poll
            new_events, current_offset = mgr.GetEvents(session_id, message_id, current_offset)
            for se in new_events:
                d = stream_event_to_dict(se)
                yield d
                if d.get("response_type") in _TERMINAL:
                    return
            if since_hb >= heartbeat_every:
                since_hb = 0.0
                yield {
                    "id": "",
                    "response_type": "heartbeat",
                    "content": "",
                    "done": False,
                    "data": {},
                }
            if timeout > 0 and waited >= timeout:
                return

    return _gen()
