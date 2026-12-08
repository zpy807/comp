"""可选：把内存中的 span 批次 POST 到 Langfuse OTLP 端点。失败不抛错。"""

from __future__ import annotations

import base64
import json
import logging
import threading
import time
import urllib.error
import urllib.request
from typing import Any

from ragbase.tracing.langfuse.config import Config

_log = logging.getLogger("ragbase.langfuse")


class InMemorySpanRecorder:
    """测试与无 OTel SDK 时的 span 缓冲。"""

    def __init__(self, max_size: int = 2048):
        self._lock = threading.Lock()
        self._spans: list[dict[str, Any]] = []
        self.max_size = max_size

    def record(self, span: dict[str, Any]) -> None:
        with self._lock:
            if len(self._spans) >= self.max_size:
                self._spans.pop(0)
            self._spans.append(span)

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._spans)

    def clear(self) -> None:
        with self._lock:
            self._spans.clear()


class OTLPHTTPExporter:
    """尽力而为的 OTLP/HTTP JSON 导出；不可达时静默丢弃。"""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._lock = threading.Lock()
        self._buffer: list[dict[str, Any]] = []
        endpoint = cfg.host.rstrip("/") + "/api/public/otel/v1/traces"
        self.endpoint = endpoint
        token = base64.b64encode(f"{cfg.public_key}:{cfg.secret_key}".encode()).decode()
        self._auth = f"Basic {token}"

    def export(self, spans: list[dict[str, Any]]) -> None:
        if not spans:
            return
        with self._lock:
            self._buffer.extend(spans)
            if len(self._buffer) < self.cfg.flush_at:
                return
            batch = self._buffer[: self.cfg.flush_at]
            self._buffer = self._buffer[self.cfg.flush_at :]
        self._send(batch)

    def flush(self) -> None:
        with self._lock:
            batch = self._buffer
            self._buffer = []
        self._send(batch)

    def _send(self, batch: list[dict[str, Any]]) -> None:
        if not batch:
            return
        # 简化 JSON body：不是完整 OTLP protobuf，仅用于 Lite/自建探测；
        # 正式部署建议装 opentelemetry 并用 SDK exporter。
        body = json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": batch}]}]}).encode()
        req = urllib.request.Request(
            self.endpoint,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": self._auth,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.cfg.request_timeout) as resp:
                _ = resp.read()
        except Exception as exc:  # noqa: BLE001 — 绝不打断业务
            if self.cfg.debug:
                _log.warning("langfuse export failed: %s", exc)
