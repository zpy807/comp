"""对齐 Go internal/ratelimit：本地滑动窗口；无 Redis 时仍可用。"""

from __future__ import annotations

import threading
import time
import uuid
from collections import defaultdict


class _LocalBucket:
    __slots__ = ("timestamps", "lock")

    def __init__(self) -> None:
        self.timestamps: list[float] = []
        self.lock = threading.Lock()


class Limiter:
    def __init__(
        self,
        key_prefix: str = "rl:",
        window_seconds: float = 60.0,
        instance_id: str | None = None,
    ):
        self.key_prefix = key_prefix
        self.window = float(window_seconds) if window_seconds > 0 else 60.0
        self.instance_id = instance_id or str(uuid.uuid4())
        self._buckets: dict[str, _LocalBucket] = defaultdict(_LocalBucket)
        self._map_lock = threading.Lock()

    def Allow(self, key: str, max_requests: int) -> bool:
        """返回 True 表示放行。"""
        if max_requests <= 0:
            return True
        now = time.time()
        cutoff = now - self.window
        with self._map_lock:
            bucket = self._buckets[self.key_prefix + key]
        with bucket.lock:
            bucket.timestamps = [t for t in bucket.timestamps if t > cutoff]
            if len(bucket.timestamps) >= max_requests:
                return False
            bucket.timestamps.append(now)
            return True

    def allow(self, key: str, max_requests: int) -> bool:
        return self.Allow(key, max_requests)


def new_public_auth_limiter() -> Limiter:
    """邀请注册等公开接口：每 IP 每分钟 30 次。"""
    return Limiter(key_prefix="auth:public:", window_seconds=60.0)
