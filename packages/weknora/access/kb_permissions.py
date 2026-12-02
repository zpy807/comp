"""对照 WeKnora internal/application/access/context.go 的 KBPermissions。"""

from __future__ import annotations

from dataclasses import dataclass

from weknora.access.context import has_kb_grant
from weknora.access.kb_shares import KBShareLookup, KBSharePermissions, NewKBSharePermissions
from weknora.types.caller_context import (
    authorize_tenant_api_key_knowledge_bases,
    caller_from_context,
)
from weknora.types.org_roles import ORG_ROLE_VIEWER, org_role_valid


@dataclass
class KBPermissions:
    shares: KBSharePermissions | None

    def Check(
        self, kb_id: str, owner_tenant_id: int, required: str
    ) -> tuple[bool, Exception | None]:
        if not kb_id or int(owner_tenant_id or 0) == 0 or not org_role_valid(required):
            return False, None
        try:
            authorize_tenant_api_key_knowledge_bases(kb_id)
        except PermissionError as exc:
            return False, exc

        caller = caller_from_context()
        if (
            caller.tenant_id == int(owner_tenant_id) and required == ORG_ROLE_VIEWER
        ) or has_kb_grant(kb_id, int(owner_tenant_id), required):
            return True, None
        if caller.tenant_id == 0 or caller.tenant_id == int(owner_tenant_id):
            return False, None
        if self.shares is None:
            return False, None
        return self.shares.Check(kb_id, required)


def NewKBPermissions(shares: KBShareLookup | None) -> KBPermissions:
    caller = caller_from_context()
    return KBPermissions(
        shares=NewKBSharePermissions(shares, caller.tenant_id, caller.role),
    )


def kb_read_permissions(shares: KBShareLookup | None) -> KBPermissions:
    """对照 kbReadPermissions：无 user_id 时不做组织共享扩展。"""
    caller = caller_from_context()
    if not caller.user_id:
        shares = None
    return NewKBPermissions(shares)
