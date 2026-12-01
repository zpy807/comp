"""请求上下文中的 Trace 存取。"""

from __future__ import annotations

from contextvars import ContextVar
from typing import TYPE_CHECKING, Any, Optional

from weknora.types.tracing import LANGFUSE_TRACE_CONTEXT_KEY

if TYPE_CHECKING:
    from weknora.tracing.langfuse.tracer import Trace

_trace_var: ContextVar[Optional["Trace"]] = ContextVar("weknora_langfuse_trace", default=None)
_traceparent_var: ContextVar[str] = ContextVar("weknora_traceparent", default="")


def with_trace(trace: "Trace") -> None:
    _trace_var.set(trace)


def current_trace() -> Optional["Trace"]:
    return _trace_var.get()


def TraceFromContext(ctx: Any = None) -> tuple[Optional["Trace"], bool]:
    t = _trace_var.get()
    return t, t is not None


def TraceparentFromContext(ctx: Any = None) -> str:
    return _traceparent_var.get() or ""


def AttachTraceparent(ctx: Any, traceparent: str) -> Any:
    if traceparent:
        _traceparent_var.set(traceparent)
    return ctx


def set_traceparent(traceparent: str) -> None:
    _traceparent_var.set(traceparent or "")
