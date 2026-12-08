"""对照官方 OrganizationHandler：创建组织、共享 KB、列表 HTTP。"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ragbase.api.organization_routes import mount_organization_routes
from ragbase.services.util import new_id
from ragbase.store.db import RagbaseKnowledgeBase, make_ragbase_session_factory
from ragbase.types.org_roles import ORG_ROLE_ADMIN, ORG_ROLE_EDITOR, ORG_ROLE_VIEWER


def _app(db_path: str):
    factory = make_ragbase_session_factory(f"sqlite:///{db_path}")
    app = FastAPI()
    mount_organization_routes(app, factory)
    return app, factory


def test_create_list_org_share_and_shared_kb_list(tmp_path):
    app, factory = _app(str(tmp_path / "org_share.db"))
    client = TestClient(app)

    # 租户 1 创建组织（自动成为 org admin）
    r = client.post(
        "/api/v1/organizations",
        json={"name": "协作空间", "description": "跨租户共享"},
        headers={"X-Tenant-Id": "1", "X-User-Id": "u1"},
    )
    assert r.status_code == 201, r.text
    org = r.json()["data"]
    assert org["name"] == "协作空间"
    assert org["my_role"] == ORG_ROLE_ADMIN
    assert org["is_owner"] is True
    assert org["invite_code"]
    org_id = org["id"]

    listed = client.get("/api/v1/organizations", headers={"X-Tenant-Id": "1"})
    assert listed.status_code == 200
    body = listed.json()["data"]
    assert body["total"] == 1
    assert body["organizations"][0]["id"] == org_id
    assert org_id in body["resource_counts"]["knowledge_bases"]["by_organization"]

    # 租户 1 自有 KB
    session = factory()
    kb_id = new_id()
    session.add(
        RagbaseKnowledgeBase(
            id=kb_id,
            name="源库",
            type="document",
            tenant_id=1,
            vector_store_id="vs-secret-owner",
        )
    )
    session.commit()
    session.close()

    # 共享到组织
    share_resp = client.post(
        f"/api/v1/knowledge-bases/{kb_id}/shares",
        json={"organization_id": org_id, "permission": ORG_ROLE_EDITOR},
        headers={"X-Tenant-Id": "1", "X-User-Id": "u1"},
    )
    assert share_resp.status_code == 201, share_resp.text
    assert share_resp.json()["data"]["permission"] == ORG_ROLE_EDITOR

    owner_shares = client.get(
        f"/api/v1/knowledge-bases/{kb_id}/shares",
        headers={"X-Tenant-Id": "1"},
    )
    assert owner_shares.status_code == 200
    assert owner_shares.json()["data"]["total"] == 1

    # 源租户自己看不到「共享给我」列表（跳过同租户源）
    own_shared = client.get(
        "/api/v1/shared-knowledge-bases",
        headers={"X-Tenant-Id": "1", "X-Tenant-Role": "owner"},
    )
    assert own_shared.status_code == 200
    assert own_shared.json()["data"] == []
    assert own_shared.json()["total"] == 0

    # 租户 2 加入组织为 viewer，应能看到共享库且剥离 vector_store_id
    from datetime import datetime, timezone

    from ragbase.store.db import RagbaseOrgTenantMember

    session = factory()
    session.add(
        RagbaseOrgTenantMember(
            id=new_id(),
            organization_id=org_id,
            tenant_id=2,
            role=ORG_ROLE_VIEWER,
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
    )
    session.commit()
    session.close()

    shared = client.get(
        "/api/v1/shared-knowledge-bases",
        headers={"X-Tenant-Id": "2", "X-Tenant-Role": "contributor"},
    )
    assert shared.status_code == 200, shared.text
    rows = shared.json()["data"]
    assert shared.json()["total"] == 1
    assert len(rows) == 1
    row = rows[0]
    assert row["organization_id"] == org_id
    assert row["permission"] == ORG_ROLE_VIEWER  # min(editor, viewer)
    assert row["knowledge_base"]["id"] == kb_id
    assert "vector_store_id" not in row["knowledge_base"]
    assert row["knowledge_base"]["vector_store_source"] == "shared"

    # 租户 Viewer 再封顶一次：即便组织角色更高，也只能 viewer
    shared_viewer_tenant = client.get(
        "/api/v1/shared-knowledge-bases",
        headers={"X-Tenant-Id": "2", "X-Tenant-Role": "viewer"},
    )
    assert shared_viewer_tenant.json()["data"][0]["permission"] == ORG_ROLE_VIEWER

    # 非所有者列共享记录被拒
    forbidden = client.get(
        f"/api/v1/knowledge-bases/{kb_id}/shares",
        headers={"X-Tenant-Id": "2"},
    )
    assert forbidden.status_code == 403


def test_capabilities_organizations_supported():
    from ragbase.api.soft_compat_routes import mount_soft_compat

    app = FastAPI()
    mount_soft_compat(app)
    client = TestClient(app)
    caps = client.get("/api/v1/system/capabilities").json()["data"]["capabilities"]
    assert caps["organizations"]["supported"] is True
