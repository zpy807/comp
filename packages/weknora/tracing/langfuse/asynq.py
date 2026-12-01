"""异步任务侧追踪：从 payload 恢复 traceparent / 注入 lf_* 字段。"""

from __future__ import annotations

from typing import Any

from weknora.tracing.langfuse.context import AttachTraceparent, TraceparentFromContext
from weknora.tracing.langfuse.manager import GetManager
from weknora.tracing.langfuse.tracer import SpanOptions, TraceOptions
from weknora.types.tracing import TracingContext


def InjectTracing(payload: dict[str, Any] | None, tracing: TracingContext | None = None) -> dict[str, Any]:
    data = dict(payload or {})
    tc = tracing or TracingContext()
    if not tc.langfuse_traceparent:
        tc.langfuse_traceparent = TraceparentFromContext()
    data.update(tc.to_payload())
    return data


def AsynqMiddleware(task_type: str, payload: dict[str, Any] | None = None):
    """返回 (trace, span)；调用方在 finally 里 Finish。"""
    mgr = GetManager()
    payload = payload or {}
    tc = TracingContext.from_payload(payload)
    if tc.langfuse_traceparent:
        AttachTraceparent(None, tc.langfuse_traceparent)
    if not mgr or not mgr.Enabled():
        return None, None
    name = f"asynq.{task_type}" if task_type else "asynq.task"
    trace = mgr.StartTrace(
        TraceOptions(
            name=name,
            user_id=tc.langfuse_user_id,
            session_id=tc.langfuse_session_id,
            metadata={
                "task_type": task_type,
                "payload_preview": str(payload)[:1024],
            },
        )
    )
    span = mgr.StartSpan(trace, SpanOptions(name="asynq.execute", metadata={"task_type": task_type}))
    return trace, span
