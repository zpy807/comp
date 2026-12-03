"""对照 WeKnora memory/scope.go：从请求上下文解析记忆空间。"""

from __future__ import annotations

from dataclasses import dataclass, replace

from weknora.types.caller_context import (
    caller_from_context,
    tenant_id_from_context,
)
from weknora.types.principal import principal_from_context


class ErrNoMemoryScope(Exception):
    """对照 ErrNoMemoryScope：上下文里没有可归属的主体。"""

    def __init__(self) -> None:
        super().__init__("memory: no principal in context")


@dataclass(frozen=True)
class MemoryScope:
    tenant_id: int = 0
    subject_id: str = ""
    generation: str | None = None

    def Valid(self) -> bool:
        return int(self.tenant_id or 0) > 0 and bool(str(self.subject_id or "").strip())

    def WithGeneration(self, generation: str) -> MemoryScope:
        """对照 WithGeneration：已有 fence 时不覆盖。"""
        if self.generation is not None:
            return self
        return replace(self, generation=str(generation or ""))


def resolve_scope() -> MemoryScope:
    """
    对照 ResolveScope：
    - 工作区用 Caller.TenantID（共享智能体时仍是聊天者自己的空间）
    - Caller 无租户时回退 TenantIDContextKey
    - SubjectID = Principal.StorageID()
    """
    caller = caller_from_context()
    tenant_id = int(caller.tenant_id or 0)
    if tenant_id == 0:
        tid, ok = tenant_id_from_context()
        if not ok or tid == 0:
            raise ErrNoMemoryScope()
        tenant_id = tid
    principal, ok = principal_from_context()
    if not ok:
        raise ErrNoMemoryScope()
    subject_id = principal.StorageID()
    if not subject_id:
        raise ErrNoMemoryScope()
    return MemoryScope(tenant_id=tenant_id, subject_id=subject_id)
