"""对照官方 stream.NewStreamManager：无 Redis 时退回进程内 Memory。"""

from __future__ import annotations

from weknora.stream.memory_manager import MemoryStreamManager, NewMemoryStreamManager

_MANAGER: MemoryStreamManager | None = None


def get_stream_manager() -> MemoryStreamManager:
    global _MANAGER
    if _MANAGER is None:
        _MANAGER = NewMemoryStreamManager()
    return _MANAGER


def set_stream_manager_for_tests(manager: MemoryStreamManager | None) -> None:
    global _MANAGER
    _MANAGER = manager


def reset_stream_manager_for_tests() -> None:
    global _MANAGER
    _MANAGER = NewMemoryStreamManager()
