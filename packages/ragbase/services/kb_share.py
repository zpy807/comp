"""对照 Ragbase kbShareService：组织共享与三维权限封顶。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from ragbase.services.util import new_id
from ragbase.store.db import RagbaseKBShare, RagbaseKnowledgeBase, RagbaseOrganization, RagbaseOrgTenantMember
from ragbase.types.org_roles import (
    ORG_ROLE_EDITOR,
    ORG_ROLE_VIEWER,
    min_org_role,
    org_role_has_permission,
    org_role_valid,
)
from ragbase.types.tenant_roles import TENANT_ROLE_VIEWER


class ErrKBNotFound(LookupError):
    def __init__(self) -> None:
        super().__init__("knowledge base not found")


class ErrNotKBOwner(PermissionError):
    def __init__(self) -> None:
        super().__init__("only knowledge base owner can list its shares")


def apply_tenant_role_cap(permission: str, caller_tenant_role: str) -> str:
    """租户 Viewer 在共享资源上最高只能是组织 Viewer。"""
    if caller_tenant_role == TENANT_ROLE_VIEWER and org_role_has_permission(
        permission, ORG_ROLE_EDITOR
    ):
        return ORG_ROLE_VIEWER
    return permission


@dataclass
class SharedKnowledgeBaseInfo:
    knowledge_base: Any
    share_id: str
    organization_id: str
    org_name: str
    permission: str
    source_tenant_id: int
    shared_at: datetime | None = None


class KBShareService:
    def __init__(self, session: Session):
        self.session = session

    def _live_org(self, org_id: str) -> RagbaseOrganization | None:
        row = self.session.get(RagbaseOrganization, org_id)
        if row is None or row.deleted_at is not None:
            return None
        return row

    def _tenant_member(self, org_id: str, tenant_id: int) -> RagbaseOrgTenantMember | None:
        return (
            self.session.query(RagbaseOrgTenantMember)
            .filter(
                RagbaseOrgTenantMember.organization_id == org_id,
                RagbaseOrgTenantMember.tenant_id == int(tenant_id),
                RagbaseOrgTenantMember.deleted_at.is_(None),
            )
            .first()
        )

    def ListByKnowledgeBase(self, kb_id: str) -> list[RagbaseKBShare]:
        return (
            self.session.query(RagbaseKBShare)
            .filter(
                RagbaseKBShare.knowledge_base_id == kb_id,
                RagbaseKBShare.deleted_at.is_(None),
            )
            .all()
        )

    def ListSharesByKnowledgeBase(self, kb_id: str, tenant_id: int) -> list[RagbaseKBShare]:
        """列出 KB 共享记录；调用方租户必须是 KB 所有者。"""
        kb = self.session.get(RagbaseKnowledgeBase, kb_id)
        if kb is None or kb.deleted_at is not None:
            raise ErrKBNotFound()
        if int(kb.tenant_id) != int(tenant_id):
            raise ErrNotKBOwner()
        return self.ListByKnowledgeBase(kb_id)

    def ListSharedKnowledgeBaseIDsByOrganizations(
        self, org_ids: list[str], tenant_id: int
    ) -> dict[str, list[str]]:
        """按组织返回直接共享到该组织的 KB ID（含本租户共享出去的）。"""
        _ = tenant_id
        out: dict[str, list[str]] = {oid: [] for oid in org_ids}
        if not org_ids:
            return out
        shares = (
            self.session.query(RagbaseKBShare)
            .filter(
                RagbaseKBShare.organization_id.in_(org_ids),
                RagbaseKBShare.deleted_at.is_(None),
            )
            .all()
        )
        for share in shares:
            bucket = out.setdefault(share.organization_id, [])
            if share.knowledge_base_id not in bucket:
                bucket.append(share.knowledge_base_id)
        return out

    def CheckTenantKBPermission(
        self,
        kb_id: str,
        caller_tenant_id: int,
        caller_tenant_role: str,
    ) -> tuple[str, bool, Exception | None]:
        """
        effective = min(share.Permission, tenant_org_role, tenant_role_cap)
        """
        try:
            shares = self.ListByKnowledgeBase(kb_id)
        except Exception as exc:  # noqa: BLE001 — 对齐官方透传基础设施错误
            return "", False, exc

        highest = ""
        is_shared = False
        for share in shares:
            if self._live_org(share.organization_id) is None:
                continue
            if self._tenant_member(share.organization_id, share.source_tenant_id) is None:
                continue
            tm = self._tenant_member(share.organization_id, caller_tenant_id)
            if tm is None:
                continue
            is_shared = True
            effective = min_org_role(share.permission, tm.role)
            effective = apply_tenant_role_cap(effective, caller_tenant_role)
            if not highest or org_role_has_permission(effective, highest):
                highest = effective
        return highest, is_shared, None

    def HasTenantKBPermission(
        self,
        kb_id: str,
        caller_tenant_id: int,
        caller_tenant_role: str,
        required_role: str,
    ) -> tuple[bool, Exception | None]:
        role, shared, err = self.CheckTenantKBPermission(
            kb_id, caller_tenant_id, caller_tenant_role
        )
        ok = (
            err is None
            and shared
            and org_role_valid(role)
            and org_role_valid(required_role)
            and org_role_has_permission(role, required_role)
        )
        return ok, err

    def ShareKnowledgeBase(
        self,
        kb_id: str,
        org_id: str,
        *,
        user_id: str,
        tenant_id: int,
        permission: str = ORG_ROLE_VIEWER,
    ) -> RagbaseKBShare:
        kb = self.session.get(RagbaseKnowledgeBase, kb_id)
        if kb is None or kb.deleted_at is not None:
            raise ValueError("knowledge base not found")
        if int(kb.tenant_id) != int(tenant_id):
            raise PermissionError("only knowledge base owner can share")
        if self._live_org(org_id) is None:
            raise ValueError("organization not found")
        member = self._tenant_member(org_id, tenant_id)
        if member is None or not org_role_has_permission(member.role, ORG_ROLE_EDITOR):
            raise PermissionError("only editors and admins can share knowledge bases")
        if not org_role_valid(permission):
            permission = ORG_ROLE_VIEWER

        existing = (
            self.session.query(RagbaseKBShare)
            .filter(
                RagbaseKBShare.knowledge_base_id == kb_id,
                RagbaseKBShare.organization_id == org_id,
                RagbaseKBShare.deleted_at.is_(None),
            )
            .first()
        )
        if existing is not None:
            existing.permission = permission
            existing.shared_by_user_id = user_id
            self.session.commit()
            return existing

        row = RagbaseKBShare(
            id=new_id(),
            knowledge_base_id=kb_id,
            organization_id=org_id,
            shared_by_user_id=user_id,
            source_tenant_id=int(tenant_id),
            permission=permission,
        )
        self.session.add(row)
        self.session.commit()
        return row

    def ListSharedKnowledgeBases(
        self,
        tenant_id: int,
        caller_tenant_role: str,
    ) -> list[SharedKnowledgeBaseInfo]:
        """列出当前租户经组织共享可读的外库（三维封顶；同库取最高权限）。"""
        memberships = (
            self.session.query(RagbaseOrgTenantMember)
            .filter(
                RagbaseOrgTenantMember.tenant_id == int(tenant_id),
                RagbaseOrgTenantMember.deleted_at.is_(None),
            )
            .all()
        )
        member_by_org = {m.organization_id: m for m in memberships}
        if not member_by_org:
            return []
        shares = (
            self.session.query(RagbaseKBShare)
            .filter(
                RagbaseKBShare.organization_id.in_(list(member_by_org.keys())),
                RagbaseKBShare.deleted_at.is_(None),
            )
            .all()
        )
        kb_info_map: dict[str, SharedKnowledgeBaseInfo] = {}
        for share in shares:
            if int(share.source_tenant_id) == int(tenant_id):
                continue
            if self._live_org(share.organization_id) is None:
                continue
            if self._tenant_member(share.organization_id, share.source_tenant_id) is None:
                continue
            tm = member_by_org.get(share.organization_id)
            if tm is None:
                continue
            kb = self.session.get(RagbaseKnowledgeBase, share.knowledge_base_id)
            if kb is None or kb.deleted_at is not None:
                continue
            if int(kb.tenant_id) == int(tenant_id):
                continue
            effective = min_org_role(share.permission, tm.role)
            effective = apply_tenant_role_cap(effective, caller_tenant_role)
            if not org_role_valid(effective) or not org_role_has_permission(
                effective, ORG_ROLE_VIEWER
            ):
                continue
            org = self._live_org(share.organization_id)
            info = SharedKnowledgeBaseInfo(
                knowledge_base=kb,
                share_id=share.id,
                organization_id=share.organization_id,
                org_name=(org.name if org else ""),
                permission=effective,
                source_tenant_id=int(share.source_tenant_id),
                shared_at=share.created_at,
            )
            existing = kb_info_map.get(share.knowledge_base_id)
            if existing is None:
                kb_info_map[share.knowledge_base_id] = info
            elif org_role_has_permission(effective, existing.permission) and effective != existing.permission:
                kb_info_map[share.knowledge_base_id] = info
        return list(kb_info_map.values())
