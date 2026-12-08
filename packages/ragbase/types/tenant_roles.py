"""对照 Ragbase internal/types/tenant_member.go 的 TenantRole。"""

from __future__ import annotations

TENANT_ROLE_OWNER = "owner"
TENANT_ROLE_ADMIN = "admin"
TENANT_ROLE_CONTRIBUTOR = "contributor"
TENANT_ROLE_VIEWER = "viewer"

_TENANT_LEVEL = {
    TENANT_ROLE_OWNER: 40,
    TENANT_ROLE_ADMIN: 30,
    TENANT_ROLE_CONTRIBUTOR: 20,
    TENANT_ROLE_VIEWER: 10,
}


def tenant_role_valid(role: str | None) -> bool:
    return str(role or "") in _TENANT_LEVEL


def tenant_role_level(role: str | None) -> int:
    return _TENANT_LEVEL.get(str(role or ""), 0)


def tenant_role_has_permission(role: str | None, required: str | None) -> bool:
    return tenant_role_level(role) >= tenant_role_level(required)
