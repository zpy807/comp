"""组织与共享知识库 HTTP，对照 WeKnora OrganizationHandler。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Body, Header, HTTPException
from pydantic import BaseModel, Field

from weknora.services.kb_share import ErrKBNotFound, ErrNotKBOwner, KBShareService
from weknora.services.organization import ErrInvalidValidityDays, OrganizationService
from weknora.types.org_roles import ORG_ROLE_ADMIN
from weknora.types.tenant_roles import TENANT_ROLE_OWNER


def _ok(data: Any = None, **extra: Any) -> dict:
    body: dict[str, Any] = {"success": True}
    if data is not None:
        body["data"] = data
    body.update(extra)
    return body


def _parse_tenant(x_tenant_id: str | None) -> int:
    try:
        return int(x_tenant_id or "1")
    except ValueError:
        return 1


def _kb_shared_store_display(kb: Any) -> dict[str, Any]:
    """对照 SharedStoreDisplay：跨租户共享列表剥离 vector_store_id。"""
    payload = {
        "id": kb.id,
        "name": kb.name,
        "type": getattr(kb, "type", "document"),
        "description": getattr(kb, "description", "") or "",
        "tenant_id": int(kb.tenant_id),
        "created_at": _iso(getattr(kb, "created_at", None)),
        "updated_at": _iso(getattr(kb, "updated_at", None)),
        "vector_store_source": "shared",
        "vector_store_status": "available",
    }
    return payload


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _org_response(
    org,
    *,
    user_id: str,
    tenant_id: int,
    my_role: str = "",
    member_count: int = 0,
    share_count: int = 0,
) -> dict[str, Any]:
    is_owner = int(getattr(org, "owner_tenant_id", 0) or 0) == int(tenant_id)
    show_invite = is_owner or my_role == ORG_ROLE_ADMIN
    return {
        "id": org.id,
        "name": org.name,
        "description": org.description or "",
        "avatar": "",
        "owner_id": org.owner_id,
        "owner_tenant_id": int(org.owner_tenant_id or 0),
        "invite_code": org.invite_code if show_invite else "",
        "invite_code_expires_at": None,
        "invite_code_validity_days": 7,
        "require_approval": False,
        "searchable": False,
        "member_limit": 50,
        "member_count": member_count,
        "share_count": share_count,
        "agent_share_count": 0,
        "pending_join_request_count": 0,
        "is_owner": is_owner,
        "my_role": my_role,
        "has_pending_upgrade": False,
        "created_at": _iso(org.created_at),
        "updated_at": _iso(org.updated_at),
        "current_user_id": user_id,
    }


class CreateOrganizationIn(BaseModel):
    name: str
    description: str = ""
    avatar: str = ""
    invite_code_validity_days: int | None = None
    member_limit: int | None = None


class ShareKnowledgeBaseIn(BaseModel):
    organization_id: str
    permission: str = Field(default="viewer")


def mount_organization_routes(app, session_factory) -> None:
    router = APIRouter(prefix="/api/v1", tags=["weknora-organizations"])

    @router.post("/organizations", status_code=201)
    def create_organization(
        body: CreateOrganizationIn,
        x_tenant_id: str | None = Header(default="1"),
        x_user_id: str | None = Header(default="user-local-admin"),
    ):
        tenant_id = _parse_tenant(x_tenant_id)
        user_id = (x_user_id or "user-local-admin").strip() or "user-local-admin"
        session = session_factory()
        try:
            svc = OrganizationService(session)
            try:
                org = svc.CreateOrganization(
                    user_id,
                    tenant_id,
                    name=body.name,
                    description=body.description,
                    invite_code_validity_days=body.invite_code_validity_days,
                    member_limit=body.member_limit,
                )
            except ErrInvalidValidityDays as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            member = svc.GetTenantMember(org.id, tenant_id)
            return _ok(
                _org_response(
                    org,
                    user_id=user_id,
                    tenant_id=tenant_id,
                    my_role=(member.role if member else ORG_ROLE_ADMIN),
                    member_count=1,
                    share_count=0,
                )
            )
        finally:
            session.close()

    @router.get("/organizations")
    def list_my_organizations(
        x_tenant_id: str | None = Header(default="1"),
        x_user_id: str | None = Header(default="user-local-admin"),
    ):
        tenant_id = _parse_tenant(x_tenant_id)
        user_id = (x_user_id or "user-local-admin").strip() or "user-local-admin"
        session = session_factory()
        try:
            org_svc = OrganizationService(session)
            share_svc = KBShareService(session)
            orgs = org_svc.ListTenantOrganizations(tenant_id)
            rows = []
            kb_by_org: dict[str, int] = {}
            for org in orgs:
                member = org_svc.GetTenantMember(org.id, tenant_id)
                share_count = org_svc.CountShares(org.id)
                member_count = org_svc.CountTenantMembers(org.id)
                rows.append(
                    _org_response(
                        org,
                        user_id=user_id,
                        tenant_id=tenant_id,
                        my_role=(member.role if member else ""),
                        member_count=member_count,
                        share_count=share_count,
                    )
                )
                kb_by_org[org.id] = share_count
            ids = share_svc.ListSharedKnowledgeBaseIDsByOrganizations(
                [o.id for o in orgs], tenant_id
            )
            for oid, kid_list in ids.items():
                kb_by_org[oid] = len(kid_list)
            return _ok(
                {
                    "organizations": rows,
                    "total": len(rows),
                    "resource_counts": {
                        "knowledge_bases": {"by_organization": kb_by_org},
                        "agents": {"by_organization": {o.id: 0 for o in orgs}},
                    },
                }
            )
        finally:
            session.close()

    @router.get("/organizations/{org_id}")
    def get_organization(
        org_id: str,
        x_tenant_id: str | None = Header(default="1"),
        x_user_id: str | None = Header(default="user-local-admin"),
    ):
        tenant_id = _parse_tenant(x_tenant_id)
        user_id = (x_user_id or "user-local-admin").strip() or "user-local-admin"
        session = session_factory()
        try:
            svc = OrganizationService(session)
            org = svc.GetOrganization(org_id)
            if org is None:
                raise HTTPException(status_code=404, detail="Organization not found")
            member = svc.GetTenantMember(org_id, tenant_id)
            if member is None:
                raise HTTPException(status_code=404, detail="Organization not found")
            return _ok(
                _org_response(
                    org,
                    user_id=user_id,
                    tenant_id=tenant_id,
                    my_role=member.role,
                    member_count=svc.CountTenantMembers(org_id),
                    share_count=svc.CountShares(org_id),
                )
            )
        finally:
            session.close()

    @router.get("/shared-knowledge-bases")
    def list_shared_knowledge_bases(
        x_tenant_id: str | None = Header(default="1"),
        x_tenant_role: str | None = Header(default=TENANT_ROLE_OWNER),
    ):
        tenant_id = _parse_tenant(x_tenant_id)
        role = (x_tenant_role or TENANT_ROLE_OWNER).strip() or TENANT_ROLE_OWNER
        session = session_factory()
        try:
            infos = KBShareService(session).ListSharedKnowledgeBases(tenant_id, role)
            rows = []
            for info in infos:
                rows.append(
                    {
                        "knowledge_base": _kb_shared_store_display(info.knowledge_base),
                        "share_id": info.share_id,
                        "organization_id": info.organization_id,
                        "org_name": info.org_name,
                        "permission": info.permission,
                        "source_tenant_id": info.source_tenant_id,
                        "shared_at": _iso(info.shared_at),
                    }
                )
            return _ok(rows, total=len(rows))
        finally:
            session.close()

    @router.post("/knowledge-bases/{kb_id}/shares", status_code=201)
    def share_knowledge_base(
        kb_id: str,
        body: ShareKnowledgeBaseIn,
        x_tenant_id: str | None = Header(default="1"),
        x_user_id: str | None = Header(default="user-local-admin"),
    ):
        tenant_id = _parse_tenant(x_tenant_id)
        user_id = (x_user_id or "user-local-admin").strip() or "user-local-admin"
        session = session_factory()
        try:
            try:
                share = KBShareService(session).ShareKnowledgeBase(
                    kb_id,
                    body.organization_id,
                    user_id=user_id,
                    tenant_id=tenant_id,
                    permission=body.permission,
                )
            except PermissionError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
            except ValueError as exc:
                msg = str(exc)
                code = 404 if "not found" in msg else 400
                raise HTTPException(status_code=code, detail=msg) from exc
            return _ok(
                {
                    "id": share.id,
                    "knowledge_base_id": share.knowledge_base_id,
                    "organization_id": share.organization_id,
                    "shared_by_user_id": share.shared_by_user_id,
                    "source_tenant_id": int(share.source_tenant_id),
                    "permission": share.permission,
                    "created_at": _iso(share.created_at),
                    "updated_at": _iso(share.updated_at),
                }
            )
        finally:
            session.close()

    @router.get("/knowledge-bases/{kb_id}/shares")
    def list_kb_shares(
        kb_id: str,
        x_tenant_id: str | None = Header(default="1"),
    ):
        tenant_id = _parse_tenant(x_tenant_id)
        session = session_factory()
        try:
            try:
                shares = KBShareService(session).ListSharesByKnowledgeBase(kb_id, tenant_id)
            except ErrKBNotFound as exc:
                raise HTTPException(status_code=404, detail="Knowledge base not found") from exc
            except ErrNotKBOwner as exc:
                raise HTTPException(
                    status_code=403,
                    detail="Only the knowledge base owner can list its shares",
                ) from exc
            org_svc = OrganizationService(session)
            rows = []
            for s in shares:
                org = org_svc.GetOrganization(s.organization_id)
                rows.append(
                    {
                        "id": s.id,
                        "knowledge_base_id": s.knowledge_base_id,
                        "organization_id": s.organization_id,
                        "organization_name": (org.name if org else ""),
                        "shared_by_user_id": s.shared_by_user_id,
                        "source_tenant_id": int(s.source_tenant_id),
                        "permission": s.permission,
                        "created_at": _iso(s.created_at),
                    }
                )
            return _ok({"shares": rows, "total": len(rows)})
        finally:
            session.close()

    app.include_router(router)
