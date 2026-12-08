"""对照官方 memory/scope_test.go：ResolveScope 跟聊天者工作区，不跟执行租户。"""

from __future__ import annotations

import pytest

from ragbase.services.memory_scope import ErrNoMemoryScope, resolve_scope
from ragbase.types.caller_context import (
    Caller,
    clear_access_context,
    with_caller,
    with_execution_tenant,
    with_tenant_id,
)
from ragbase.types.principal import (
    PRINCIPAL_EMBED_VISITOR,
    PRINCIPAL_WEB_USER,
    Principal,
    with_principal,
)


def setup_function() -> None:
    clear_access_context()


def teardown_function() -> None:
    clear_access_context()


def test_resolve_scope_uses_caller_workspace_across_execution_tenant():
    """共享智能体执行租户是 42，记忆仍落在聊天者自己的工作区 7。"""
    t_caller = with_caller(Caller(tenant_id=7, user_id="alice"))
    t_principal = with_principal(Principal(type=PRINCIPAL_WEB_USER, id="alice"))
    t_exec = with_execution_tenant(42)
    try:
        # 即使请求租户键被设成执行租户，也要以 Caller 为准
        t_tid = with_tenant_id(42)
        try:
            scope = resolve_scope()
        finally:
            from ragbase.types.caller_context import reset_tenant_id

            reset_tenant_id(t_tid)
        assert scope.tenant_id == 7
        assert scope.subject_id == "web_user:alice"
    finally:
        from ragbase.types.caller_context import reset_caller, reset_execution_tenant
        from ragbase.types.principal import reset_principal

        reset_execution_tenant(t_exec)
        reset_principal(t_principal)
        reset_caller(t_caller)


def test_resolve_scope_falls_back_to_tenant_without_caller():
    t_tid = with_tenant_id(42)
    t_principal = with_principal(Principal(type=PRINCIPAL_EMBED_VISITOR, id="visitor-1"))
    try:
        scope = resolve_scope()
        assert scope.tenant_id == 42
        assert scope.subject_id == "embed_visitor:visitor-1"
    finally:
        from ragbase.types.caller_context import reset_tenant_id
        from ragbase.types.principal import reset_principal

        reset_principal(t_principal)
        reset_tenant_id(t_tid)


def test_resolve_scope_requires_tenant_and_principal():
    with pytest.raises(ErrNoMemoryScope):
        resolve_scope()
