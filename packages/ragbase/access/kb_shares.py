"""对照 Ragbase internal/application/access/kb_shares.go。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from ragbase.types.org_roles import org_role_has_permission, org_role_valid


class KBShareLookup(Protocol):
    def CheckTenantKBPermission(
        self,
        kb_id: str,
        caller_tenant_id: int,
        caller_tenant_role: str,
    ) -> tuple[str, bool, Exception | None]:
        ...


@dataclass
class _CachedShare:
    role: str = ""
    shared: bool = False
    err: Exception | None = None


@dataclass
class KBSharePermissions:
    """单次操作内缓存组织共享授权。"""

    lookup: KBShareLookup | None
    tenant_id: int
    role: str
    results: dict[str, _CachedShare] = field(default_factory=dict)

    def Permission(self, kb_id: str) -> tuple[str, bool, Exception | None]:
        if not kb_id or self.tenant_id == 0 or self.lookup is None:
            return "", False, None
        cached = self.results.get(kb_id)
        if cached is None:
            role, shared, err = self.lookup.CheckTenantKBPermission(
                kb_id, self.tenant_id, self.role
            )
            cached = _CachedShare(role=str(role or ""), shared=bool(shared), err=err)
            self.results[kb_id] = cached
        return cached.role, cached.shared, cached.err

    def Check(self, kb_id: str, required: str) -> tuple[bool, Exception | None]:
        role, shared, err = self.Permission(kb_id)
        ok = (
            err is None
            and shared
            and org_role_valid(role)
            and org_role_valid(required)
            and org_role_has_permission(role, required)
        )
        return ok, err


def NewKBSharePermissions(
    lookup: KBShareLookup | None,
    tenant_id: int,
    role: str,
) -> KBSharePermissions:
    return KBSharePermissions(lookup=lookup, tenant_id=int(tenant_id or 0), role=str(role or ""))
