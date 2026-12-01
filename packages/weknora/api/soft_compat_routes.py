"""前端联调软兼容：认证、部署能力、会话/组织空列表等。

只为了让复用的 WeKnora Vue 能进到知识库等页面，不实现完整多租户/组织能力。
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Body, Header
from pydantic import BaseModel

_NOW = datetime.now(timezone.utc).isoformat()
_DEV_USER = {
    "id": "user-local-admin",
    "username": "admin",
    "email": "admin@local",
    "avatar": "",
    "tenant_id": 1,
    "can_access_all_tenants": False,
    "is_system_admin": True,
    "is_active": True,
    "created_at": _NOW,
    "updated_at": _NOW,
}
_DEV_TENANT = {
    "id": 1,
    "name": "本地空间",
    "description": "Python 联调默认空间",
    "status": "active",
    "business": "",
    "owner_id": "user-local-admin",
    "storage_quota": 0,
    "storage_quota": 10737418240,
    "storage_used": 0,
    "created_at": _NOW,
    "updated_at": _NOW,
}
_DEV_TOKEN = "dev-local-token"
_DEV_REFRESH = "dev-local-refresh"


class LoginIn(BaseModel):
    email: str = "admin@local"
    password: str = "admin"


class RefreshIn(BaseModel):
    refreshToken: str = ""


def _ok(data=None, **extra):
    body = {"success": True}
    if data is not None:
        body["data"] = data
    body.update(extra)
    return body


def _login_payload():
    return {
        "success": True,
        "user": _DEV_USER,
        "tenant": _DEV_TENANT,
        "memberships": [{"tenant_id": 1, "tenant_name": _DEV_TENANT["name"], "role": "owner"}],
        "token": _DEV_TOKEN,
        "refresh_token": _DEV_REFRESH,
        "message": "ok",
    }


def mount_soft_compat(app) -> None:
    router = APIRouter(prefix="/api/v1", tags=["weknora-soft-compat"])

    @router.post("/auth/login")
    def auth_login(_body: LoginIn = LoginIn()):
        return _login_payload()

    @router.post("/auth/auto-setup")
    def auth_auto_setup():
        return _login_payload()

    @router.post("/auth/register")
    def auth_register(_body: LoginIn = LoginIn()):
        return _login_payload()

    @router.post("/auth/invitations/lookup")
    def auth_invitation_lookup(body: dict = Body(default_factory=dict)):
        # 公开端点：由 PublicAuthRateLimitMiddleware 按 IP 限流
        token = str((body or {}).get("token") or "").strip()
        if not token:
            return {"success": False, "error": "token required"}
        return {
            "success": True,
            "data": {
                "valid": False,
                "token_present": True,
                "tenant": None,
                "message": "invitation not found",
            },
        }

    @router.post("/auth/register-by-invite")
    def auth_register_by_invite(body: dict = Body(default_factory=dict)):
        # 公开端点：由 PublicAuthRateLimitMiddleware 按 IP 限流
        token = str((body or {}).get("token") or "").strip()
        if not token:
            return {"success": False, "error": "token required"}
        return {"success": False, "error": "invitation not found"}

    @router.get("/auth/config")
    def auth_config():
        return {
            "success": True,
            "registration_mode": "invite_only",
            "complex_password_enabled": False,
        }

    @router.get("/auth/oidc/config")
    def oidc_config():
        return {"success": True, "enabled": False}

    @router.get("/auth/me")
    def auth_me(authorization: str | None = Header(default=None)):
        _ = authorization
        return _ok(
            {
                "user": _DEV_USER,
                "tenant": _DEV_TENANT,
                "memberships": [
                    {"tenant_id": 1, "tenant_name": _DEV_TENANT["name"], "role": "owner"}
                ],
                "tenant_required": False,
                "capabilities": {
                    "can_create_tenant": False,
                    "auto_accept_invitation": False,
                },
                "preference_defaults": {"browser_search_instructions": ""},
            }
        )

    @router.get("/auth/tenant")
    def auth_tenant():
        from weknora.services.quota import get_tenant_quota

        q = get_tenant_quota(1)
        payload = {
            **_DEV_TENANT,
            "storage_quota": q["storage_quota"],
            "storage_used": q["storage_used"],
        }
        return _ok(payload)

    @router.get("/auth/validate")
    def auth_validate():
        return {"success": True, "valid": True}

    @router.post("/auth/refresh")
    def auth_refresh(_body: RefreshIn = RefreshIn()):
        return _ok({"token": _DEV_TOKEN, "refreshToken": _DEV_REFRESH})

    @router.post("/auth/logout")
    def auth_logout():
        return {"success": True, "message": "ok"}

    @router.put("/auth/me/preferences")
    def auth_prefs(body: dict = Body(default_factory=dict)):
        return _ok(body or {})

    @router.get("/system/capabilities")
    def system_capabilities():
        # 对齐官方侧栏能力：组织入口打开；沙箱/IM 等仍关闭（产物页依赖沙箱，暂不开放）。
        caps = {
            "agents": {"supported": True},
            "organizations": {"supported": True},
            "integrations.im": {"supported": False, "reason": "not-ported"},
            "integrations.embed": {"supported": True},
            "integrations.api": {"supported": True},
            "integrations.mcpserver": {"supported": False, "reason": "not-ported"},
            "settings.mcp": {"supported": False, "reason": "not-ported"},
            "settings.websearch": {"supported": True},
            "settings.vectorstore": {"supported": True},
            "settings.storage": {"supported": True},
            "settings.sandbox": {"supported": False, "reason": "not-ported"},
            "settings.sandbox.docker": {"supported": False, "reason": "not-ported"},
            "settings.sandbox.host": {"supported": False, "reason": "not-ported"},
            "settings.sandbox.remote": {"supported": False, "reason": "not-ported"},
            "settings.sandbox.user_allocation": {"supported": False, "reason": "not-ported"},
            "settings.graph": {"supported": True},
            "knowledge.graph": {"supported": True},
        }
        return _ok({"edition": "python-scope-a", "capabilities": caps})

    @router.get("/organizations")
    def list_organizations():
        return _ok(
            {
                "organizations": [],
                "total": 0,
                "resource_counts": {
                    "knowledge_bases": {"by_organization": {}},
                    "agents": {"by_organization": {}},
                },
            }
        )

    @router.get("/shared-knowledge-bases")
    def shared_kbs():
        return _ok([])

    @router.get("/shared-agents")
    def shared_agents():
        return _ok([])

    # sessions / agents 由 page_flow_routes 提供完整实现

    @router.get("/system/storage-engine-status")
    def storage_engine_status():
        return _ok(
            {
                "engines": [
                    {
                        "name": "local",
                        "allowed": True,
                        "available": True,
                        "description": "本地文件存储",
                    }
                ],
                "allowed_providers": ["local"],
                "minio_env_available": False,
            }
        )

    @router.get("/tenants/kv/storage-engine-config")
    def storage_engine_config():
        return _ok(
            {
                "default_provider": "local",
                "local": {"path_prefix": "weknora_files"},
                "minio": {
                    "mode": "",
                    "endpoint": "",
                    "access_key_id": "",
                    "secret_access_key": "",
                    "bucket_name": "",
                    "use_ssl": False,
                    "path_prefix": "",
                },
                "cos": {
                    "secret_id": "",
                    "secret_key": "",
                    "region": "",
                    "bucket_name": "",
                    "app_id": "",
                    "path_prefix": "",
                },
                "tos": {
                    "endpoint": "",
                    "region": "",
                    "access_key": "",
                    "secret_key": "",
                    "bucket_name": "",
                    "path_prefix": "",
                },
                "s3": {
                    "endpoint": "",
                    "region": "",
                    "access_key": "",
                    "secret_key": "",
                    "bucket_name": "",
                    "path_prefix": "",
                },
                "oss": {
                    "endpoint": "",
                    "region": "",
                    "access_key": "",
                    "secret_key": "",
                    "bucket_name": "",
                    "path_prefix": "",
                },
                "ks3": {
                    "endpoint": "",
                    "region": "",
                    "access_key": "",
                    "secret_key": "",
                    "bucket_name": "",
                    "path_prefix": "",
                },
                "obs": {
                    "endpoint": "",
                    "region": "",
                    "access_key": "",
                    "secret_key": "",
                    "bucket_name": "",
                    "path_prefix": "",
                },
            }
        )

    @router.put("/tenants/kv/storage-engine-config")
    def put_storage_engine_config(body: dict = Body(default_factory=dict)):
        return _ok(body or {"default_provider": "local", "local": {"path_prefix": "weknora_files"}})

    @router.get("/tenants/kv/parser-engine-config")
    def get_parser_engine_config():
        from weknora.docparser.tenant_config import (
            default_parser_engine_config,
            get_parser_engine_config as _get,
        )

        return _ok(_get() or default_parser_engine_config())

    @router.put("/tenants/kv/parser-engine-config")
    def put_parser_engine_config(body: dict = Body(default_factory=dict)):
        from weknora.docparser.tenant_config import set_parser_engine_config

        return _ok(set_parser_engine_config(body or {}))

    @router.get("/tenants/kv/retrieval-config")
    def get_retrieval_config():
        from weknora.retrieve.tenant_config import get_retrieval_config as _get

        return _ok(_get(1).to_dict())

    @router.put("/tenants/kv/retrieval-config")
    def put_retrieval_config(body: dict = Body(default_factory=dict)):
        from weknora.retrieve.tenant_config import set_retrieval_config

        return _ok(set_retrieval_config(1, body or {}).to_dict())

    # GET /models 由 mount_model_routes 提供真实列表（含本地种子）

    # /notifications 由 mount_automation_routes 提供真实实现

    @router.get("/system/info")
    def system_info():
        from weknora.config.loader import get_app_config
        from weknora.graph.config import graph_database_engine

        cfg = get_app_config()
        return _ok(
            {
                "version": "python-scope-a",
                "edition": "python-scope-a",
                "models_configured": True,
                "aes_key_configured": cfg.aes_key_configured,
                "ollama_base_url": cfg.ollama_base_url,
                "graph_database_engine": graph_database_engine(),
            }
        )

    @router.get("/me/invitations/pending-count")
    def pending_invites():
        return _ok({"count": 0})

    @router.get("/me/browser")
    def me_browser():
        return _ok({"enabled": False})

    @router.get("/tenants/kv/assistant-config")
    def assistant_config():
        return _ok({})

    @router.get("/web-search-providers")
    def web_search_providers():
        return _ok([])

    @router.get("/im-channels")
    def im_channels():
        return _ok([])

    @router.get("/embed-channels")
    def embed_channels():
        return _ok([])

    app.include_router(router)
