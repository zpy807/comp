"""Langfuse Manager：全局单例；无密钥时全程 no-op。"""

from __future__ import annotations

import random
import threading
import time
import uuid
from typing import Any

from weknora.tracing.langfuse.config import Config, load_config_from_env
from weknora.tracing.langfuse.exporter import InMemorySpanRecorder, OTLPHTTPExporter
from weknora.tracing.langfuse.tracer import (
    Generation,
    GenerationOptions,
    Span,
    SpanOptions,
    Trace,
    TraceOptions,
)

_global_lock = threading.RLock()
_global: "Manager | None" = None


class Manager:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._closed = False
        self._recorder = InMemorySpanRecorder(max_size=cfg.queue_size or 2048)
        self._exporter: OTLPHTTPExporter | None = None
        if cfg.enabled:
            self._exporter = OTLPHTTPExporter(cfg)

    def Enabled(self) -> bool:
        return bool(self.cfg.enabled) and not self._closed

    def enabled(self) -> bool:
        return self.Enabled()

    def _sample_ok(self) -> bool:
        rate = float(self.cfg.sample_rate or 1.0)
        if rate >= 1.0:
            return True
        if rate <= 0:
            return False
        return random.random() < rate

    def _new_id(self) -> str:
        return uuid.uuid4().hex

    def _record_span(self, span: dict[str, Any]) -> None:
        if not self.Enabled():
            return
        self._recorder.record(span)
        if self._exporter is not None:
            self._exporter.export([span])

    def StartTrace(self, opts: TraceOptions | None = None) -> Trace:
        opts = opts or TraceOptions()
        if not self.Enabled() or not self._sample_ok():
            return Trace(id="", manager=self, metadata={}, _attrs={"name": opts.name or "trace"})
        tid = self._new_id()
        meta = dict(opts.metadata or {})
        if opts.user_id:
            meta["user.id"] = opts.user_id
        if opts.session_id:
            meta["session.id"] = opts.session_id
        if opts.environment or self.cfg.environment:
            meta["langfuse.environment"] = opts.environment or self.cfg.environment
        if opts.release or self.cfg.release:
            meta["langfuse.release"] = opts.release or self.cfg.release
        if opts.tags:
            meta["langfuse.trace.tags"] = list(opts.tags)
        if opts.input is not None:
            meta["langfuse.trace.input"] = opts.input
        self._record_span(
            {
                "id": tid,
                "name": opts.name or "trace",
                "type": "trace",
                "metadata": meta,
                "started_at": time.time(),
            }
        )
        return Trace(id=tid, manager=self, metadata=meta, _attrs={"name": opts.name or "trace"})

    def StartGeneration(self, parent: Trace | Span | None, opts: GenerationOptions | None = None) -> Generation:
        opts = opts or GenerationOptions()
        if not self.Enabled():
            return Generation(id="", manager=self, model=opts.model, name=opts.name)
        gid = self._new_id()
        self._record_span(
            {
                "id": gid,
                "parent_id": getattr(parent, "id", "") if parent else "",
                "name": opts.name or "generation",
                "type": "generation",
                "model": opts.model,
                "input": opts.input,
                "metadata": opts.metadata or {},
                "model_parameters": opts.model_parameters or {},
                "started_at": time.time(),
            }
        )
        return Generation(id=gid, manager=self, model=opts.model, name=opts.name or "generation")

    def StartSpan(self, parent: Trace | Span | None, opts: SpanOptions | None = None) -> Span:
        opts = opts or SpanOptions()
        if not self.Enabled():
            return Span(id="", manager=self, name=opts.name)
        sid = self._new_id()
        self._record_span(
            {
                "id": sid,
                "parent_id": getattr(parent, "id", "") if parent else "",
                "name": opts.name or "span",
                "type": "span",
                "input": opts.input,
                "metadata": opts.metadata or {},
                "started_at": time.time(),
            }
        )
        return Span(id=sid, manager=self, name=opts.name or "span")

    def Flush(self) -> None:
        if self._exporter is not None:
            self._exporter.flush()

    def Close(self) -> None:
        self.Flush()
        self._closed = True

    def SnapshotSpans(self) -> list[dict[str, Any]]:
        return self._recorder.snapshot()


def Init(cfg: Config | None = None) -> Manager:
    global _global
    cfg = cfg or load_config_from_env()
    try:
        cfg.Validate()
    except ValueError:
        cfg = Config(enabled=False)
    m = Manager(cfg)
    with _global_lock:
        _global = m
    return m


def GetManager() -> Manager | None:
    with _global_lock:
        return _global
