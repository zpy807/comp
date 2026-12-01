"""按助手消息订阅续跑 SSE：resolve 后立刻开跑，continue-stream 再挂接。"""

from __future__ import annotations

import queue
import threading
from typing import Any, Iterator

_END = object()


class StreamQueue:
    def __init__(self) -> None:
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

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._q.put(_END)

    def iter_events(self, *, timeout: float = 60.0) -> Iterator[dict[str, Any]]:
        # 先吐已缓冲的，再阻塞等新事件
        seen = 0
        while True:
            with self._lock:
                buffered = list(self.events[seen:])
                closed = self._closed and seen >= len(self.events)
            for ev in buffered:
                seen += 1
                yield ev
            if closed:
                return
            try:
                item = self._q.get(timeout=timeout)
            except queue.Empty:
                return
            if item is _END:
                with self._lock:
                    rest = list(self.events[seen:])
                for ev in rest:
                    yield ev
                return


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
            q = StreamQueue()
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
