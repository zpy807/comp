"""Trace / Span / Generation 句柄（无 OTel 时用内存 recorder）。"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from weknora.tracing.langfuse.manager import Manager


@dataclass
class TraceOptions:
    name: str = ""
    user_id: str = ""
    session_id: str = ""
    input: Any = None
    metadata: dict[str, Any] | None = None
    tags: list[str] | None = None
    environment: str = ""
    release: str = ""


@dataclass
class GenerationOptions:
    name: str = ""
    model: str = ""
    input: Any = None
    metadata: dict[str, Any] | None = None
    model_parameters: dict[str, Any] | None = None


@dataclass
class SpanOptions:
    name: str = ""
    input: Any = None
    metadata: dict[str, Any] | None = None


@dataclass
class Trace:
    id: str = ""
    manager: Any = None
    metadata: dict[str, Any] = field(default_factory=dict)
    _ended: bool = False
    _attrs: dict[str, Any] = field(default_factory=dict)

    def Finish(self, output: Any = None, metadata: dict[str, Any] | None = None) -> None:
        if self._ended or self.manager is None or not self.manager.Enabled():
            self._ended = True
            return
        merged = {**self.metadata, **(metadata or {})}
        self.manager._record_span(
            {
                "id": self.id,
                "name": self._attrs.get("name", "trace"),
                "type": "trace",
                "output": output,
                "metadata": merged,
                "ended_at": time.time(),
            }
        )
        self._ended = True


@dataclass
class Generation:
    id: str = ""
    manager: Any = None
    model: str = ""
    name: str = ""
    _ended: bool = False

    def Finish(
        self,
        output: Any = None,
        *,
        usage: dict[str, Any] | None = None,
        level: str = "",
        status_message: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if self._ended or self.manager is None or not self.manager.Enabled():
            self._ended = True
            return
        self.manager._record_span(
            {
                "id": self.id,
                "name": self.name or "generation",
                "type": "generation",
                "model": self.model,
                "output": output,
                "usage": usage or {},
                "level": level,
                "status_message": status_message,
                "metadata": metadata or {},
                "ended_at": time.time(),
            }
        )
        self._ended = True


@dataclass
class Span:
    id: str = ""
    manager: Any = None
    name: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    _ended: bool = False

    def Finish(self, output: Any = None, metadata: dict[str, Any] | None = None) -> None:
        if self._ended or self.manager is None or not self.manager.Enabled():
            self._ended = True
            return
        merged = {**self.metadata, **(metadata or {})}
        self.manager._record_span(
            {
                "id": self.id,
                "name": self.name or "span",
                "type": "span",
                "output": output,
                "metadata": merged,
                "ended_at": time.time(),
            }
        )
        self._ended = True


def new_id() -> str:
    return uuid.uuid4().hex
