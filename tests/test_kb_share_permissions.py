"""对照官方共享 KB 权限图 / buildSearchTargets 过滤。"""

from __future__ import annotations

from ragbase.access import (
    HasKBGrant,
    KBAccess,
    NewKBPermissions,
    NewKBSharePermissions,
    WithSharedAgent,
    kb_read_permissions,
)
from ragbase.services.kb_share import KBShareService, apply_tenant_role_cap
from ragbase.services.search_targets import build_search_targets_for_session
from ragbase.services.util import new_id
from ragbase.store.db import (
    RagbaseKnowledge,
    RagbaseKnowledgeBase,
    RagbaseOrganization,
    RagbaseOrgTenantMember,
    make_ragbase_session_factory,
)
from ragbase.types.caller_context import (
    Caller,
    TenantAPIKeyScope,
    caller_from_context,
    clear_access_context,
    use_caller,
    with_execution_tenant,
    with_tenant_api_key_scope,
)
from ragbase.types.org_roles import ORG_ROLE_ADMIN, ORG_ROLE_EDITOR, ORG_ROLE_VIEWER
from ragbase.types.search_scope import build_search_targets
from ragbase.types.tenant_roles import (
    TENANT_ROLE_ADMIN,
    TENANT_ROLE_CONTRIBUTOR,
    TENANT_ROLE_VIEWER,
)


class _StubShares:
    def __init__(self, mapping: dict[str, tuple[str, bool]] | None = None):
        self.mapping = mapping or {}
        self.calls: list[tuple[str, int, str]] = []

    def CheckTenantKBPermission(self, kb_id, caller_tenant_id, caller_tenant_role):
        self.calls.append((kb_id, int(caller_tenant_id), str(caller_tenant_role)))
        role, shared = self.mapping.get(kb_id, ("", False))
        return role, shared, None


def setup_function():
    clear_access_context()


def teardown_function():
    clear_access_context()


def test_kb_share_permissions_cache_per_operation():
    stub = _StubShares({"kb": (ORG_ROLE_EDITOR, True)})
    perms = NewKBSharePermissions(stub, 1, TENANT_ROLE_CONTRIBUTOR)
    for required in (ORG_ROLE_VIEWER, ORG_ROLE_EDITOR, ORG_ROLE_ADMIN):
        allowed, err = perms.Check("kb", required)
        assert err is None
        assert allowed is (required != ORG_ROLE_ADMIN)
    assert len([c for c in stub.calls if c[0] == "kb"]) == 1


def test_kb_permissions_owner_shortcut_only_grants_read():
    with use_caller(Caller(tenant_id=1, user_id="u1", role=TENANT_ROLE_CONTRIBUTOR)):
        perms = NewKBPermissions(None)
        assert perms.Check("kb", 1, ORG_ROLE_VIEWER)[0] is True
        assert perms.Check("kb", 1, ORG_ROLE_EDITOR)[0] is False


def test_execution_tenant_does_not_grant_ownership():
    with use_caller(Caller(tenant_id=1, user_id="u1", role=TENANT_ROLE_CONTRIBUTOR)):
        with_execution_tenant(2)
        stub = _StubShares()
        allowed, err = NewKBPermissions(stub).Check("private", 2, ORG_ROLE_VIEWER)
        assert err is None
        assert allowed is False
        assert stub.calls and stub.calls[0][1] == 1


def test_shared_agent_grant_scope():
    class _Agent:
        tenant_id = 2
        config = type("C", (), {"kb_selection_mode": "selected", "knowledge_bases": ["selected"]})()

    with use_caller(Caller(tenant_id=1, user_id="u1", role=TENANT_ROLE_CONTRIBUTOR)):
        WithSharedAgent(_Agent())
        assert HasKBGrant("selected", 2, ORG_ROLE_VIEWER) is True
        assert HasKBGrant("private", 2, ORG_ROLE_VIEWER) is False
        assert HasKBGrant("selected", 2, ORG_ROLE_EDITOR) is False


def test_apply_tenant_role_cap_pins_viewer():
    assert apply_tenant_role_cap(ORG_ROLE_ADMIN, TENANT_ROLE_VIEWER) == ORG_ROLE_VIEWER
    assert apply_tenant_role_cap(ORG_ROLE_EDITOR, TENANT_ROLE_CONTRIBUTOR) == ORG_ROLE_EDITOR


def test_build_search_targets_skips_unauthorized_shared_kb():
    kbs = [
        {"id": "own", "tenant_id": 1, "type": "document"},
        {"id": "granted", "tenant_id": 2, "type": "document"},
        {"id": "private", "tenant_id": 2, "type": "document"},
    ]
    stub = _StubShares({"granted": (ORG_ROLE_VIEWER, True)})
    with use_caller(Caller(tenant_id=1, user_id="u1", role=TENANT_ROLE_CONTRIBUTOR)):
        # 精确上游授权
        access = KBAccess(
            knowledge_base=type("KB", (), {"id": "granted", "tenant_id": 2})(),
            caller=caller_from_context(),
            effective_tenant_id=2,
            permission=ORG_ROLE_VIEWER,
        )
        access.WithGrant()
        perms = kb_read_permissions(stub)
        targets = build_search_targets(
            knowledge_base_ids=["own", "granted", "private"],
            tag_scopes=[{"knowledge_base_id": "private", "tag_ids": ["tag"]}],
            kb_rows=kbs,
            permissions=perms,
            caller_tenant_id=1,
            tenant_id=1,
        )
        got = sorted(t.knowledge_base_id for t in targets)
        assert got == ["granted", "own"]
        assert all(t.tenant_id in (1, 2) for t in targets)


def test_check_tenant_kb_permission_3d_cap_db():
    factory = make_ragbase_session_factory("sqlite:///:memory:")
    session = factory()
    org_id = new_id()
    session.add(
        RagbaseOrganization(id=org_id, name="org", owner_id="u", owner_tenant_id=2)
    )
    session.add(
        RagbaseOrgTenantMember(
            id=new_id(), organization_id=org_id, tenant_id=2, role=ORG_ROLE_ADMIN
        )
    )
    session.add(
        RagbaseOrgTenantMember(
            id=new_id(), organization_id=org_id, tenant_id=1, role=ORG_ROLE_EDITOR
        )
    )
    session.add(
        RagbaseKnowledgeBase(id="kb-shared", name="shared", tenant_id=2, type="document")
    )
    session.commit()

    svc = KBShareService(session)
    svc.ShareKnowledgeBase(
        "kb-shared",
        org_id,
        user_id="owner",
        tenant_id=2,
        permission=ORG_ROLE_ADMIN,
    )
    role, shared, err = svc.CheckTenantKBPermission("kb-shared", 1, TENANT_ROLE_VIEWER)
    assert err is None and shared is True
    assert role == ORG_ROLE_VIEWER  # 租户 Viewer 封顶

    role2, shared2, err2 = svc.CheckTenantKBPermission(
        "kb-shared", 1, TENANT_ROLE_CONTRIBUTOR
    )
    assert err2 is None and shared2 is True
    assert role2 == ORG_ROLE_EDITOR  # min(admin share, editor membership)


def test_build_search_targets_for_session_with_db_share():
    factory = make_ragbase_session_factory("sqlite:///:memory:")
    session = factory()
    org_id = new_id()
    session.add(RagbaseOrganization(id=org_id, name="org", owner_id="u", owner_tenant_id=2))
    session.add(
        RagbaseOrgTenantMember(
            id=new_id(), organization_id=org_id, tenant_id=2, role=ORG_ROLE_ADMIN
        )
    )
    session.add(
        RagbaseOrgTenantMember(
            id=new_id(), organization_id=org_id, tenant_id=1, role=ORG_ROLE_VIEWER
        )
    )
    session.add(RagbaseKnowledgeBase(id="own", name="own", tenant_id=1, type="document"))
    session.add(
        RagbaseKnowledgeBase(id="shared", name="shared", tenant_id=2, type="document")
    )
    session.add(
        RagbaseKnowledgeBase(id="secret", name="secret", tenant_id=2, type="document")
    )
    session.add(
        RagbaseKnowledge(
            id="k-shared",
            tenant_id=2,
            knowledge_base_id="shared",
            title="s",
            type="file",
        )
    )
    session.commit()
    KBShareService(session).ShareKnowledgeBase(
        "shared", org_id, user_id="owner", tenant_id=2, permission=ORG_ROLE_VIEWER
    )

    with use_caller(Caller(tenant_id=1, user_id="u1", role=TENANT_ROLE_CONTRIBUTOR)):
        targets = build_search_targets_for_session(
            session,
            knowledge_base_ids=["own", "shared", "secret"],
            knowledge_ids=["k-shared"],
        )
        got = sorted(t.knowledge_base_id for t in targets)
        assert "own" in got
        assert "shared" in got
        assert "secret" not in got
        shared_t = next(t for t in targets if t.knowledge_base_id == "shared")
        assert shared_t.tenant_id == 2


def test_api_key_scope_blocks_kb():
    with use_caller(Caller(tenant_id=1, user_id="u1", role=TENANT_ROLE_ADMIN)):
        with_tenant_api_key_scope(
            TenantAPIKeyScope(full_access=False, knowledge_base_ids=("allowed",))
        )
        perms = NewKBPermissions(None)
        assert perms.Check("allowed", 1, ORG_ROLE_VIEWER)[0] is True
        allowed, err = perms.Check("other", 1, ORG_ROLE_VIEWER)
        assert allowed is False
        assert err is not None
