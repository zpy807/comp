"""对齐 Go internal/types/tracing.go — 跨进程传播的可观测上下文。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class TracingContext:
    """嵌入异步任务 payload，把 Langfuse/W3C 追踪信息带到 worker。"""

    langfuse_trace_id: str = ""
    langfuse_parent_observation_id: str = ""
    langfuse_traceparent: str = ""
    langfuse_user_id: str = ""
    langfuse_session_id: str = ""

    def set_langfuse_tracing(self, other: "TracingContext") -> None:
        self.langfuse_trace_id = other.langfuse_trace_id
        self.langfuse_parent_observation_id = other.langfuse_parent_observation_id
        self.langfuse_traceparent = other.langfuse_traceparent
        self.langfuse_user_id = other.langfuse_user_id
        self.langfuse_session_id = other.langfuse_session_id

    def get_langfuse_tracing(self) -> "TracingContext":
        return TracingContext(
            langfuse_trace_id=self.langfuse_trace_id,
            langfuse_parent_observation_id=self.langfuse_parent_observation_id,
            langfuse_traceparent=self.langfuse_traceparent,
            langfuse_user_id=self.langfuse_user_id,
            langfuse_session_id=self.langfuse_session_id,
        )

    def to_payload(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.langfuse_trace_id:
            out["lf_trace_id"] = self.langfuse_trace_id
        if self.langfuse_parent_observation_id:
            out["lf_parent_obs_id"] = self.langfuse_parent_observation_id
        if self.langfuse_traceparent:
            out["lf_traceparent"] = self.langfuse_traceparent
        if self.langfuse_user_id:
            out["lf_user_id"] = self.langfuse_user_id
        if self.langfuse_session_id:
            out["lf_session_id"] = self.langfuse_session_id
        return out

    @classmethod
    def from_payload(cls, data: dict[str, Any] | None) -> "TracingContext":
        data = data or {}
        return cls(
            langfuse_trace_id=str(data.get("lf_trace_id") or ""),
            langfuse_parent_observation_id=str(data.get("lf_parent_obs_id") or ""),
            langfuse_traceparent=str(data.get("lf_traceparent") or ""),
            langfuse_user_id=str(data.get("lf_user_id") or ""),
            langfuse_session_id=str(data.get("lf_session_id") or ""),
        )


class LangfuseTracingCarrier(Protocol):
    def set_langfuse_tracing(self, other: TracingContext) -> None: ...

    def get_langfuse_tracing(self) -> TracingContext: ...


# 请求级 context key（字符串，避免跨包私有对象）
REQUEST_ID_CONTEXT_KEY = "weknora.request_id"
LANGFUSE_TRACE_CONTEXT_KEY = "weknora.langfuse_trace"
