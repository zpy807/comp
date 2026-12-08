"""对照 Ragbase Caller / API Key scope / execution tenant（进程内 contextvars）。"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass, field, replace
from typing import Any, Iterator

from ragbase.types.tenant_roles import TENANT_ROLE_CONTRIBUTOR, tenant_role_valid


@dataclass(frozen=True)
class Caller:
    tenant_id: int = 0
    user_id: str = ""
    role: str = TENANT_ROLE_CONTRIBUTOR

    def normalize(self) -> Caller:
        role = self.role if tenant_role_valid(self.role) else TENANT_ROLE_CONTRIBUTOR
        return replace(self, role=role, user_id=str(self.user_id or ""))


@dataclass(frozen=True)
class TenantAPIKeyScope:
    full_access: bool = False
    knowledge_base_ids: tuple[str, ...] = ()
    capabilities: tuple[str, ...] = ()

    def normalize(self) -> TenantAPIKeyScope:
        ids = tuple(sorted({str(x) for x in self.knowledge_base_ids if x}))
        caps = tuple(sorted({str(x) for x in self.capabilities if x}))
        return TenantAPIKeyScope(
            full_access=bool(self.full_access),
            knowledge_base_ids=ids,
            capabilities=caps,
        )

    def is_knowledge_base_restricted(self) -> bool:
        return not self.full_access and bool(self.knowledge_base_ids)

    def allows_knowledge_base(self, kb_id: str) -> bool:
        if self.full_access or not self.knowledge_base_ids:
            return True
        return str(kb_id or "") in self.knowledge_base_ids

    def allows_knowledge_bases(self, kb_ids: list[str] | tuple[str, ...]) -> bool:
        return all(self.allows_knowledge_base(x) for x in kb_ids)


@dataclass(frozen=True)
class KBGrant:
    caller: Caller
    kb_id: str
    tenant_id: int
    permission: str
    task: bool = False


@dataclass(frozen=True)
class AgentGrant:
    caller: Caller
    scope: Any


_caller_var: ContextVar[Caller] = ContextVar("ragbase_caller", default=Caller())
_tenant_id_var: ContextVar[int] = ContextVar("ragbase_tenant_id", default=0)
_execution_tenant_var: ContextVar[int | None] = ContextVar("ragbase_execution_tenant", default=None)
_kb_grants_var: ContextVar[tuple[KBGrant, ...]] = ContextVar("ragbase_kb_grants", default=())
_agent_grant_var: ContextVar[AgentGrant | None] = ContextVar("ragbase_agent_grant", default=None)
_api_key_scope_var: ContextVar[TenantAPIKeyScope | None] = ContextVar(
    "ragbase_api_key_scope", default=None
)


def caller_from_context() -> Caller:
    return _caller_var.get().normalize()


def with_caller(caller: Caller) -> Token:
    return _caller_var.set(caller.normalize())


def reset_caller(token: Token) -> None:
    _caller_var.reset(token)


def with_tenant_id(tenant_id: int) -> Token:
    """对照 TenantIDContextKey：请求工作区租户。"""
    return _tenant_id_var.set(int(tenant_id or 0))


def reset_tenant_id(token: Token) -> None:
    _tenant_id_var.reset(token)


def tenant_id_from_context() -> tuple[int, bool]:
    tid = int(_tenant_id_var.get() or 0)
    if tid:
        return tid, True
    return 0, False


def with_execution_tenant(tenant_id: int) -> Token:
    return _execution_tenant_var.set(int(tenant_id))


def reset_execution_tenant(token: Token) -> None:
    _execution_tenant_var.reset(token)


def execution_tenant_from_context() -> int | None:
    return _execution_tenant_var.get()


def kb_grants_from_context() -> tuple[KBGrant, ...]:
    return _kb_grants_var.get()


def set_kb_grants(grants: tuple[KBGrant, ...]) -> Token:
    return _kb_grants_var.set(tuple(grants))


def reset_kb_grants(token: Token) -> None:
    _kb_grants_var.reset(token)


def agent_grant_from_context() -> AgentGrant | None:
    return _agent_grant_var.get()


def set_agent_grant(grant: AgentGrant | None) -> Token:
    return _agent_grant_var.set(grant)


def reset_agent_grant(token: Token) -> None:
    _agent_grant_var.reset(token)


def api_key_scope_from_context() -> TenantAPIKeyScope | None:
    return _api_key_scope_var.get()


def with_tenant_api_key_scope(scope: TenantAPIKeyScope) -> Token:
    return _api_key_scope_var.set(scope.normalize())


def reset_tenant_api_key_scope(token: Token) -> None:
    _api_key_scope_var.reset(token)


def authorize_tenant_api_key_knowledge_bases(*kb_ids: str) -> None:
    scope = api_key_scope_from_context()
    if scope is None or not scope.is_knowledge_base_restricted():
        return
    ids = [str(x) for x in kb_ids if x]
    if ids and not scope.allows_knowledge_bases(ids):
        raise PermissionError("API key scope does not allow one or more knowledge bases")


def authorize_tenant_api_key_knowledge_targets(
    kb_ids: list[str] | None,
    knowledge_ids: list[str] | None,
) -> None:
    """对照 AuthorizeTenantAPIKeyKnowledgeTargets。"""
    scope = api_key_scope_from_context()
    if scope is None or not scope.is_knowledge_base_restricted():
        return
    if knowledge_ids:
        raise PermissionError(
            "API key scope does not allow knowledge_ids without a verified knowledge base"
        )
    requested = [str(x) for x in (kb_ids or []) if x]
    if requested and not scope.allows_knowledge_bases(requested):
        raise PermissionError("API key scope does not allow one or more knowledge bases")


def filter_knowledge_bases_for_tenant_api_key_scope(
    requested_kb_ids: list[str] | None,
    resolved_kb_ids: list[str] | None,
) -> list[str]:
    """对照 FilterKnowledgeBasesForTenantAPIKeyScope。"""
    resolved = [str(x) for x in (resolved_kb_ids or []) if x]
    scope = api_key_scope_from_context()
    if scope is None or not scope.is_knowledge_base_restricted():
        return resolved
    requested = [str(x) for x in (requested_kb_ids or []) if x]
    if requested:
        if not scope.allows_knowledge_bases(requested):
            raise PermissionError("API key scope does not allow one or more knowledge bases")
        return resolved
    allowed = set(scope.knowledge_base_ids)
    return [kid for kid in resolved if kid in allowed]


@contextmanager
def use_caller(caller: Caller) -> Iterator[Caller]:
    token = with_caller(caller)
    try:
        yield caller_from_context()
    finally:
        reset_caller(token)


def clear_access_context() -> None:
    """测试/请求结束时清空授权相关 contextvars。"""
    _caller_var.set(Caller())
    _tenant_id_var.set(0)
    _execution_tenant_var.set(None)
    _kb_grants_var.set(())
    _agent_grant_var.set(None)
    _api_key_scope_var.set(None)
    try:
        from ragbase.types.principal import clear_principal_context

        clear_principal_context()
    except Exception:
        pass
