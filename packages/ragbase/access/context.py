"""对照 Ragbase internal/application/access/context.go + knowledgebase.go 授权上下文。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ragbase.types.caller_context import (
    AgentGrant,
    Caller,
    KBGrant,
    agent_grant_from_context,
    authorize_tenant_api_key_knowledge_bases,
    caller_from_context,
    kb_grants_from_context,
    set_agent_grant,
    set_kb_grants,
    with_caller,
    with_execution_tenant,
)
from ragbase.types.org_roles import ORG_ROLE_VIEWER, org_role_has_permission, org_role_valid
from ragbase.types.shared_agent_scope import new_shared_agent_kb_scope


@dataclass
class KBAccess:
    knowledge_base: Any
    caller: Caller
    effective_tenant_id: int
    permission: str
    operation_permission: str = ""

    def WithGrant(self) -> None:
        """把本次授权写入当前上下文（不改调用方身份）。"""
        if self.knowledge_base is None:
            return
        kb_id = str(getattr(self.knowledge_base, "id", "") or "")
        if not kb_id:
            return
        caller = self.caller.normalize()
        with_caller(caller)
        permission = self.permission
        if (
            org_role_valid(self.operation_permission)
            and org_role_has_permission(permission, self.operation_permission)
        ):
            permission = self.operation_permission
        grants = list(kb_grants_from_context())
        grants.append(
            KBGrant(
                caller=caller,
                kb_id=kb_id,
                tenant_id=int(self.effective_tenant_id),
                permission=str(permission),
            )
        )
        set_kb_grants(tuple(grants))

    def apply(self) -> None:
        """写入授权并切换执行租户到 KB 属主。"""
        self.WithGrant()
        with_execution_tenant(int(self.effective_tenant_id))


def has_kb_grant(kb_id: str, tenant_id: int, required: str) -> bool:
    """对照 HasKBGrant：只认已解析的授权，不从执行租户推断所有权。"""
    if not org_role_valid(required):
        return False
    try:
        authorize_tenant_api_key_knowledge_bases(kb_id)
    except PermissionError:
        return False
    caller = caller_from_context()
    if not kb_id or int(tenant_id or 0) == 0:
        return False
    for grant in kb_grants_from_context():
        if (
            (caller.tenant_id != 0 or grant.task)
            and grant.caller == caller
            and grant.kb_id == kb_id
            and grant.tenant_id == int(tenant_id)
            and org_role_has_permission(grant.permission, required)
        ):
            return True
    agent = agent_grant_from_context()
    return (
        agent is not None
        and caller.tenant_id != 0
        and required == ORG_ROLE_VIEWER
        and agent.caller == caller
        and bool(getattr(agent.scope, "allows", lambda *_: False)(kb_id, int(tenant_id)))
    )


# 官方同名导出
HasKBGrant = has_kb_grant


def with_shared_agent(agent: Any | None) -> None:
    """对照 WithSharedAgent：绑定已授权共享智能体的 KB 范围。"""
    caller = caller_from_context()
    scope = new_shared_agent_kb_scope(agent)
    set_agent_grant(AgentGrant(caller=caller, scope=scope))
    if agent is None:
        return
    tenant_id = int(getattr(agent, "tenant_id", 0) or 0)
    if tenant_id == 0 and isinstance(agent, dict):
        tenant_id = int(agent.get("tenant_id") or 0)
    if tenant_id:
        with_execution_tenant(tenant_id)


WithSharedAgent = with_shared_agent
