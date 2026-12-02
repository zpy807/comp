"""对照 WeKnora SessionBusyGate：发送与回滚的进程内互斥。"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field


class ErrSessionRewindLocked(RuntimeError):
    def __init__(self) -> None:
        super().__init__("sandbox: session rewind already in progress")


class ErrRewindSourceBusy(RuntimeError):
    def __init__(self) -> None:
        super().__init__("session rewind: session has an active turn")


@dataclass
class _SessionBusyState:
    send_refs: int = 0
    rewind: bool = False


@dataclass
class SessionBusyGate:
    _mu: threading.Lock = field(default_factory=threading.Lock)
    _states: dict[str, _SessionBusyState] = field(default_factory=dict)

    def _state_locked(self, session_id: str) -> _SessionBusyState:
        st = self._states.get(session_id)
        if st is None:
            st = _SessionBusyState()
            self._states[session_id] = st
        return st

    def _drop_locked(self, session_id: str, st: _SessionBusyState) -> None:
        if st.send_refs <= 0 and not st.rewind:
            self._states.pop(session_id, None)

    def HoldSend(self, session_id: str):
        """标记会话正在生成；回滚占用时失败。"""
        noop = lambda: None  # noqa: E731
        session_id = (session_id or "").strip()
        if not session_id:
            return noop, None
        with self._mu:
            st = self._state_locked(session_id)
            if st.rewind:
                return noop, ErrSessionRewindLocked()
            st.send_refs += 1
        once = threading.Lock()
        released = False

        def release() -> None:
            nonlocal released
            with once:
                if released:
                    return
                released = True
            with self._mu:
                cur = self._states.get(session_id)
                if cur is None:
                    return
                cur.send_refs -= 1
                if cur.send_refs < 0:
                    cur.send_refs = 0
                self._drop_locked(session_id, cur)

        return release, None

    def TryLockRewind(self, session_id: str):
        """独占回滚；发送占用或已有回滚时失败。"""
        noop = lambda: None  # noqa: E731
        session_id = (session_id or "").strip()
        if not session_id:
            return noop, None
        with self._mu:
            st = self._state_locked(session_id)
            if st.rewind or st.send_refs > 0:
                return noop, ErrRewindSourceBusy()
            st.rewind = True
        once = threading.Lock()
        released = False

        def release() -> None:
            nonlocal released
            with once:
                if released:
                    return
                released = True
            with self._mu:
                cur = self._states.get(session_id)
                if cur is None:
                    return
                cur.rewind = False
                self._drop_locked(session_id, cur)

        return release, None

    def RewindHeld(self, session_id: str) -> bool:
        session_id = (session_id or "").strip()
        if not session_id:
            return False
        with self._mu:
            st = self._states.get(session_id)
            return st is not None and st.rewind


# 容器级单例：发送与回滚共用同一把闸
_DEFAULT_GATE = SessionBusyGate()


def default_busy_gate() -> SessionBusyGate:
    return _DEFAULT_GATE
