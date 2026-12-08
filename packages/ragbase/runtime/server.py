"""进程 uptime（运维面板用）。"""

from __future__ import annotations

import time

_started_at: float | None = None


def MarkServerStarted() -> None:
    global _started_at
    _started_at = time.time()


def ServerUptime() -> float:
    if _started_at is None:
        return 0.0
    return max(0.0, time.time() - _started_at)
