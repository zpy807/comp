"""审计保留策略：默认 90 天；0 表示禁用清扫。"""

from __future__ import annotations

import os
import threading
import time
from typing import Callable

from weknora.logger import logger as wlog


def resolve_retention_days() -> int:
    raw = (os.getenv("WEKNORA_AUDIT_RETENTION_DAYS") or "").strip()
    if raw == "":
        return 90
    try:
        n = int(raw)
    except ValueError:
        return 90
    if n < 0:
        raise ValueError("WEKNORA_AUDIT_RETENTION_DAYS must be >= 0")
    return n


class AuditLogRetentionRunner:
    def __init__(self, purge_fn: Callable[[int], int], *, days: int | None = None):
        self.purge_fn = purge_fn
        self.days = days if days is not None else resolve_retention_days()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def Start(self, *, initial_delay_sec: float = 600.0, interval_sec: float = 86400.0) -> None:
        if self.days <= 0:
            return
        if self._thread and self._thread.is_alive():
            return

        def _loop() -> None:
            if self._stop.wait(initial_delay_sec):
                return
            while not self._stop.is_set():
                try:
                    n = self.purge_fn(self.days)
                    wlog.info(None, "audit retention purged", deleted=n, days=self.days)
                except Exception as exc:  # noqa: BLE001
                    wlog.warn(None, "audit retention failed", error=str(exc))
                if self._stop.wait(interval_sec):
                    break

        self._thread = threading.Thread(target=_loop, name="audit-retention", daemon=True)
        self._thread.start()

    def Stop(self) -> None:
        self._stop.set()
