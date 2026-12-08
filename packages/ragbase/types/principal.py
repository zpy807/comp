"""对照 Ragbase internal/types/principal.go：终端调用方身份。"""

from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass, replace

PRINCIPAL_WEB_USER = "web_user"
PRINCIPAL_API_TENANT = "api_tenant"
PRINCIPAL_API_PLATFORM = "api_platform"
PRINCIPAL_API_EXTERNAL_USER = "api_external_user"
PRINCIPAL_IM_USER = "im_user"
PRINCIPAL_EMBED_CHANNEL = "embed_channel"
PRINCIPAL_EMBED_SESSION = "embed_session"
PRINCIPAL_EMBED_VISITOR = "embed_visitor"
PRINCIPAL_MCP_ENDPOINT = "mcp_endpoint"

SESSION_OWNER_API_TENANT_KEY_PREFIX = "api_tenant_key:"
SESSION_OWNER_API_EXTERNAL_USER_PREFIX = PRINCIPAL_API_EXTERNAL_USER + ":"


@dataclass(frozen=True)
class Principal:
    type: str = ""
    id: str = ""
    acting_via: str = ""

    def Normalize(self) -> Principal:
        return replace(
            self,
            type=str(self.type or "").strip(),
            id=str(self.id or "").strip(),
            acting_via=str(self.acting_via or "").strip(),
        )

    def Valid(self) -> bool:
        p = self.Normalize()
        return bool(p.type and p.id)

    def StorageID(self) -> str:
        p = self.Normalize()
        if not p.Valid():
            return ""
        return f"{p.type}:{p.id}"


_principal_var: ContextVar[Principal | None] = ContextVar("ragbase_principal", default=None)
_user_id_var: ContextVar[str] = ContextVar("ragbase_user_id", default="")
_embed_visitor_var: ContextVar[str] = ContextVar("ragbase_embed_visitor", default="")


def with_principal(principal: Principal) -> Token:
    p = principal.Normalize()
    if not p.Valid():
        return _principal_var.set(_principal_var.get())
    return _principal_var.set(p)


def reset_principal(token: Token) -> None:
    _principal_var.reset(token)


def with_user_id(user_id: str) -> Token:
    return _user_id_var.set(str(user_id or "").strip())


def reset_user_id(token: Token) -> None:
    _user_id_var.reset(token)


def user_id_from_context() -> str:
    return str(_user_id_var.get() or "").strip()


def principal_from_context() -> tuple[Principal, bool]:
    """对照 PrincipalFromContext：显式 Principal，否则回退 web_user。"""
    raw = _principal_var.get()
    if raw is not None and raw.Valid():
        return raw.Normalize(), True
    uid = user_id_from_context()
    if uid:
        return Principal(type=PRINCIPAL_WEB_USER, id=uid).Normalize(), True
    # 兼容仅设置了 Caller.user_id 的路径
    try:
        from ragbase.types.caller_context import caller_from_context

        caller = caller_from_context()
        if caller.user_id:
            return Principal(type=PRINCIPAL_WEB_USER, id=caller.user_id).Normalize(), True
    except Exception:
        pass
    return Principal(), False


def web_user_principal(user_id: str) -> Principal:
    return Principal(type=PRINCIPAL_WEB_USER, id=str(user_id or "").strip()).Normalize()


def mcp_endpoint_principal(tenant_id: int, endpoint_id: str) -> Principal:
    return Principal(
        type=PRINCIPAL_MCP_ENDPOINT,
        id=f"{int(tenant_id)}:{str(endpoint_id or '').strip()}",
    ).Normalize()


def embed_session_principal(tenant_id: int, channel_id: str, session_id: str) -> Principal:
    return Principal(
        type=PRINCIPAL_EMBED_SESSION,
        id=f"{int(tenant_id)}:{str(channel_id or '').strip()}:{str(session_id or '').strip()}",
    ).Normalize()


def embed_visitor_principal(tenant_id: int, channel_id: str, visitor_id: str) -> Principal:
    return Principal(
        type=PRINCIPAL_EMBED_VISITOR,
        id=f"{int(tenant_id)}:{str(channel_id or '').strip()}:{str(visitor_id or '').strip()}",
    ).Normalize()


def is_api_session_owner_id(owner_id: str) -> bool:
    oid = str(owner_id or "").strip()
    return oid.startswith(SESSION_OWNER_API_TENANT_KEY_PREFIX) or oid.startswith(
        SESSION_OWNER_API_EXTERNAL_USER_PREFIX
    )


def clear_principal_context() -> None:
    _principal_var.set(None)
    _user_id_var.set("")
    _embed_visitor_var.set("")
