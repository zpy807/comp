"""对照官方 internal/stream/memory_manager.go。"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any


class ErrLiveRunExists(Exception):
    """对照 ErrLiveRunExists：会话已有其它 live run。"""

    def __init__(self) -> None:
        super().__init__("session already has a live run")


@dataclass
class StreamEvent:
    id: str = ""
    type: str = ""
    content: str = ""
    done: bool = False
    timestamp: float = 0.0
    data: dict[str, Any] = field(default_factory=dict)
    usage: dict[str, Any] | None = None

    # 兼容官方字段名 ID/Type/Content
    @property
    def ID(self) -> str:
        return self.id

    @ID.setter
    def ID(self, value: str) -> None:
        self.id = value


@dataclass
class _StreamData:
    events: list[StreamEvent] = field(default_factory=list)
    steer_events: list[StreamEvent] = field(default_factory=list)
    last_updated: float = field(default_factory=time.time)
    lock: threading.RLock = field(default_factory=threading.RLock)


@dataclass
class _LiveRunMarker:
    assistant_message_id: str
    request_id: str


class MemoryStreamManager:
    """进程内 StreamManager；多副本部署须换 Redis 实现。"""

    def __init__(self) -> None:
        self._streams: dict[str, dict[str, _StreamData]] = {}
        self._live_runs: dict[str, _LiveRunMarker] = {}
        self._lock = threading.RLock()

    def _get_or_create(self, session_id: str, message_id: str) -> _StreamData:
        with self._lock:
            by_msg = self._streams.setdefault(session_id, {})
            data = by_msg.get(message_id)
            if data is None:
                data = _StreamData()
                by_msg[message_id] = data
            return data

    def _get(self, session_id: str, message_id: str) -> _StreamData | None:
        with self._lock:
            by_msg = self._streams.get(session_id)
            if by_msg is None:
                return None
            return by_msg.get(message_id)

    def AppendEvent(self, session_id: str, message_id: str, event: StreamEvent) -> None:
        stream = self._get_or_create(session_id, message_id)
        with stream.lock:
            if not event.timestamp:
                event.timestamp = time.time()
            stream.events.append(event)
            stream.last_updated = time.time()

    def ResetEvents(self, session_id: str, message_id: str) -> None:
        stream = self._get(session_id, message_id)
        if stream is None:
            return
        with stream.lock:
            stream.events = []
            stream.last_updated = time.time()

    def GetEvents(
        self, session_id: str, message_id: str, from_offset: int
    ) -> tuple[list[StreamEvent], int]:
        if from_offset < 0:
            from_offset = 0
        stream = self._get(session_id, message_id)
        if stream is None:
            return [], from_offset
        with stream.lock:
            if from_offset >= len(stream.events):
                return [], from_offset
            events = list(stream.events[from_offset:])
            return events, len(stream.events)

    def AppendSteerEvents(
        self, session_id: str, message_id: str, events: list[StreamEvent]
    ) -> None:
        stream = self._get_or_create(session_id, message_id)
        with stream.lock:
            seen = {e.id for e in stream.steer_events if e.id}
            for ev in events:
                if ev.id and ev.id in seen:
                    continue
                if ev.id:
                    seen.add(ev.id)
                if not ev.timestamp:
                    ev.timestamp = time.time()
                stream.steer_events.append(ev)
            stream.last_updated = time.time()

    def GetSteerEvents(
        self, session_id: str, message_id: str, from_offset: int
    ) -> tuple[list[StreamEvent], int]:
        if from_offset < 0:
            from_offset = 0
        stream = self._get(session_id, message_id)
        if stream is None:
            return [], from_offset
        with stream.lock:
            if from_offset >= len(stream.steer_events):
                return [], from_offset
            events = list(stream.steer_events[from_offset:])
            return events, len(stream.steer_events)

    def UpdateSteerEventData(
        self,
        session_id: str,
        message_id: str,
        event_id: str,
        data: dict[str, Any],
    ) -> bool:
        stream = self._get(session_id, message_id)
        if stream is None:
            return False
        with stream.lock:
            for i, ev in enumerate(stream.steer_events):
                if ev.id != event_id:
                    continue
                merged = dict(ev.data or {})
                merged.update(data)
                stream.steer_events[i] = StreamEvent(
                    id=ev.id,
                    type=ev.type,
                    content=ev.content,
                    done=ev.done,
                    timestamp=ev.timestamp,
                    data=merged,
                    usage=ev.usage,
                )
                stream.last_updated = time.time()
                return True
        return False

    def DeleteSteerEvent(self, session_id: str, message_id: str, event_id: str) -> bool:
        stream = self._get(session_id, message_id)
        if stream is None:
            return False
        with stream.lock:
            for i, ev in enumerate(stream.steer_events):
                if ev.id != event_id:
                    continue
                if (ev.data or {}).get("consumed") is True:
                    return False
                del stream.steer_events[i]
                stream.last_updated = time.time()
                return True
        return False

    def SetLiveRun(
        self, session_id: str, assistant_message_id: str, request_id: str
    ) -> None:
        with self._lock:
            existing = self._live_runs.get(session_id)
            if existing is not None and existing.assistant_message_id != assistant_message_id:
                raise ErrLiveRunExists()
            self._live_runs[session_id] = _LiveRunMarker(assistant_message_id, request_id)

    def ClaimLiveRun(
        self, session_id: str, assistant_message_id: str, request_id: str
    ) -> None:
        with self._lock:
            self._live_runs[session_id] = _LiveRunMarker(assistant_message_id, request_id)

    def GetLiveRun(self, session_id: str) -> tuple[str, str]:
        with self._lock:
            marker = self._live_runs.get(session_id)
            if marker is None:
                return "", ""
            return marker.assistant_message_id, marker.request_id

    def ClearLiveRun(self, session_id: str, assistant_message_id: str) -> None:
        with self._lock:
            marker = self._live_runs.get(session_id)
            if marker is not None and marker.assistant_message_id == assistant_message_id:
                del self._live_runs[session_id]

    def DropMessageStreams(self, session_id: str, message_ids: list[str]) -> None:
        if not session_id or not message_ids:
            return
        with self._lock:
            by_msg = self._streams.get(session_id)
            for mid in message_ids:
                if by_msg is not None:
                    by_msg.pop(mid, None)
                marker = self._live_runs.get(session_id)
                if marker is not None and marker.assistant_message_id == mid:
                    del self._live_runs[session_id]
            if by_msg is not None and not by_msg:
                self._streams.pop(session_id, None)


def NewMemoryStreamManager() -> MemoryStreamManager:
    return MemoryStreamManager()


def event_dict_to_stream_event(payload: dict[str, Any]) -> StreamEvent:
    """把本仓 SSE dict（response_type）转成 StreamEvent。"""
    data = payload.get("data")
    return StreamEvent(
        id=str(payload.get("id") or ""),
        type=str(payload.get("response_type") or payload.get("type") or ""),
        content=str(payload.get("content") or ""),
        done=bool(payload.get("done")),
        data=dict(data) if isinstance(data, dict) else {},
        usage=payload.get("usage") if isinstance(payload.get("usage"), dict) else None,
    )


def stream_event_to_dict(event: StreamEvent) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": event.id,
        "response_type": event.type,
        "content": event.content,
        "done": event.done,
        "data": dict(event.data or {}),
    }
    if event.usage is not None:
        out["usage"] = event.usage
    return out
