"""长期记忆相关 span 辅助。"""

from __future__ import annotations

from typing import Any

from ragbase.tracing.langfuse.context import TraceFromContext
from ragbase.tracing.langfuse.manager import GetManager
from ragbase.tracing.langfuse.tracer import SpanOptions


def StartMemorySpan(name: str, metadata: dict[str, Any] | None = None):
    mgr = GetManager()
    parent, ok = TraceFromContext()
    if not mgr or not mgr.Enabled() or not ok:
        return None
    return mgr.StartSpan(parent, SpanOptions(name=name, metadata=metadata or {}))
