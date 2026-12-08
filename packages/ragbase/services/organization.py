"""对照 Ragbase organizationService：创建/列出组织与租户成员。"""

from __future__ import annotations

import secrets
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ragbase.services.util import new_id
from ragbase.store.db import RagbaseOrganization, RagbaseOrgTenantMember
from ragbase.types.org_roles import ORG_ROLE_ADMIN

DEFAULT_INVITE_CODE_VALIDITY_DAYS = 7
VALID_INVITE_CODE_VALIDITY_DAYS = {0, 1, 7, 30}
DEFAULT_MEMBER_LIMIT = 50


class ErrInvalidValidityDays(ValueError):
    def __init__(self) -> None:
        super().__init__("invite_code_validity_days must be 0, 1, 7, or 30")


def generate_invite_code() -> str:
    return secrets.token_hex(8)


class OrganizationService:
    def __init__(self, session: Session):
        self.session = session

    def CreateOrganization(
        self,
        user_id: str,
        tenant_id: int,
        *,
        name: str,
        description: str = "",
        invite_code_validity_days: int | None = None,
        member_limit: int | None = None,
    ) -> RagbaseOrganization:
        validity_days = DEFAULT_INVITE_CODE_VALIDITY_DAYS
        if invite_code_validity_days is not None:
            if invite_code_validity_days not in VALID_INVITE_CODE_VALIDITY_DAYS:
                raise ErrInvalidValidityDays()
            validity_days = invite_code_validity_days
        limit = DEFAULT_MEMBER_LIMIT
        if member_limit is not None:
            if member_limit < 0:
                raise ValueError("member_limit must be >= 0")
            limit = member_limit
        _ = (validity_days, limit)  # 表字段首期精简，逻辑校验与官方一致

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        org = RagbaseOrganization(
            id=new_id(),
            name=str(name or "").strip(),
            description=str(description or ""),
            owner_id=user_id,
            owner_tenant_id=int(tenant_id),
            invite_code=generate_invite_code(),
            created_at=now,
            updated_at=now,
        )
        if not org.name:
            raise ValueError("name is required")
        self.session.add(org)
        self.session.flush()

        member = RagbaseOrgTenantMember(
            id=new_id(),
            organization_id=org.id,
            tenant_id=int(tenant_id),
            role=ORG_ROLE_ADMIN,
            created_at=now,
            updated_at=now,
        )
        self.session.add(member)
        self.session.commit()
        self.session.refresh(org)
        return org

    def GetOrganization(self, org_id: str) -> RagbaseOrganization | None:
        row = self.session.get(RagbaseOrganization, org_id)
        if row is None or row.deleted_at is not None:
            return None
        return row

    def GetTenantMember(self, org_id: str, tenant_id: int) -> RagbaseOrgTenantMember | None:
        return (
            self.session.query(RagbaseOrgTenantMember)
            .filter(
                RagbaseOrgTenantMember.organization_id == org_id,
                RagbaseOrgTenantMember.tenant_id == int(tenant_id),
                RagbaseOrgTenantMember.deleted_at.is_(None),
            )
            .first()
        )

    def ListTenantOrganizations(self, tenant_id: int) -> list[RagbaseOrganization]:
        memberships = (
            self.session.query(RagbaseOrgTenantMember)
            .filter(
                RagbaseOrgTenantMember.tenant_id == int(tenant_id),
                RagbaseOrgTenantMember.deleted_at.is_(None),
            )
            .all()
        )
        out: list[RagbaseOrganization] = []
        for m in memberships:
            org = self.GetOrganization(m.organization_id)
            if org is not None:
                out.append(org)
        return out

    def CountTenantMembers(self, org_id: str) -> int:
        return (
            self.session.query(RagbaseOrgTenantMember)
            .filter(
                RagbaseOrgTenantMember.organization_id == org_id,
                RagbaseOrgTenantMember.deleted_at.is_(None),
            )
            .count()
        )

    def CountShares(self, org_id: str) -> int:
        from ragbase.store.db import RagbaseKBShare

        return (
            self.session.query(RagbaseKBShare)
            .filter(
                RagbaseKBShare.organization_id == org_id,
                RagbaseKBShare.deleted_at.is_(None),
            )
            .count()
        )
