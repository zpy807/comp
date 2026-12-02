"""对照 WeKnora internal/types/organization.go 的 OrgMemberRole。"""

from __future__ import annotations

ORG_ROLE_ADMIN = "admin"
ORG_ROLE_EDITOR = "editor"
ORG_ROLE_VIEWER = "viewer"

_ORG_LEVEL = {
    ORG_ROLE_ADMIN: 3,
    ORG_ROLE_EDITOR: 2,
    ORG_ROLE_VIEWER: 1,
}


def org_role_valid(role: str | None) -> bool:
    return str(role or "") in _ORG_LEVEL


def org_role_has_permission(role: str | None, required: str | None) -> bool:
    """本角色是否至少达到 required。"""
    return _ORG_LEVEL.get(str(role or ""), 0) >= _ORG_LEVEL.get(str(required or ""), 0)


def min_org_role(a: str | None, b: str | None) -> str:
    """取更低的组织角色；空串视为更低。"""
    left = str(a or "")
    right = str(b or "")
    if not left:
        return right
    if not right:
        return left
    if org_role_has_permission(left, right):
        return right
    return left
