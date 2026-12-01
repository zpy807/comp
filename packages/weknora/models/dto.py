"""列表/详情响应脱敏，对齐 dto.NewModelResponse。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from weknora.models.crypto import decrypt_secret
from weknora.models.providers.builtins import all_secret_extra_keys
from weknora.models.runtime.resolve import resolve_catalog


def _iso(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.isoformat()
    return str(v)


def model_to_response(
    row: Any,
    *,
    is_system_admin: bool = True,
    can_view_integration: bool = True,
    default_for: list[str] | None = None,
) -> dict[str, Any]:
    """从不返回 api_key / app_secret 明文。"""
    params_raw = dict(getattr(row, "parameters", None) or {})
    api_key_stored = str(params_raw.get("api_key") or "")
    app_secret_stored = str(params_raw.get("app_secret") or "")
    extra = dict(params_raw.get("extra_config") or {})
    secret_keys = all_secret_extra_keys()

    is_builtin = bool(getattr(row, "is_builtin", False))
    can_manage_builtin = is_builtin and is_system_admin

    params: dict[str, Any] = {
        "base_url": params_raw.get("base_url") or "",
        "interface_type": params_raw.get("interface_type") or "",
        "embedding_parameters": params_raw.get("embedding_parameters") or {},
        "parameter_size": params_raw.get("parameter_size") or "",
        "provider": params_raw.get("provider") or "",
        "extra_config": {k: v for k, v in extra.items() if k not in secret_keys},
        "custom_headers": dict(params_raw.get("custom_headers") or {}),
        "supports_vision": bool(params_raw.get("supports_vision")),
        "context_window": int(params_raw.get("context_window") or 0) or None,
        "max_output_tokens": int(params_raw.get("max_output_tokens") or 0) or None,
        "max_concurrency": int(params_raw.get("max_concurrency") or 0) or None,
        "app_id": params_raw.get("app_id") or "",
        "spec": params_raw.get("spec"),
    }
    # 去掉 None 可选字段显得更干净
    for k in ("context_window", "max_output_tokens", "max_concurrency"):
        if not params[k]:
            params.pop(k, None)
    if not params.get("extra_config"):
        params.pop("extra_config", None)
    if not params.get("custom_headers"):
        params.pop("custom_headers", None)
    if not params.get("spec"):
        params.pop("spec", None)
    if not params.get("app_id"):
        params.pop("app_id", None)

    if not can_view_integration and not can_manage_builtin:
        params["base_url"] = ""
        params.pop("extra_config", None)
        params.pop("custom_headers", None)
        params.pop("spec", None)
    if is_builtin and not can_manage_builtin:
        params["base_url"] = ""
        params.pop("extra_config", None)
        params.pop("custom_headers", None)
        params.pop("app_id", None)
        params.pop("spec", None)

    creds = None
    if (not is_builtin) or can_manage_builtin:
        creds = {
            "api_key": {"configured": bool(decrypt_secret(api_key_stored) or api_key_stored)},
            "app_secret": {
                "configured": bool(decrypt_secret(app_secret_stored) or app_secret_stored)
            },
        }
        for key in secret_keys:
            if str(extra.get(key) or "").strip():
                creds[key] = {"configured": True}

    caps = None
    source = getattr(row, "source", "") or ""
    mtype = getattr(row, "type", "") or ""
    if source == "remote" and mtype in ("KnowledgeQA", "VLLM", "Embedding", "Rerank"):
        try:
            caps = resolve_catalog(
                provider=str(params_raw.get("provider") or ""),
                model=str(getattr(row, "name", "") or ""),
                base_url=str(params_raw.get("base_url") or ""),
                model_type=mtype,
                spec=params_raw.get("spec"),
            ).get("capabilities")
        except Exception:
            caps = None

    out: dict[str, Any] = {
        "id": getattr(row, "id", ""),
        "tenant_id": getattr(row, "tenant_id", 1),
        "name": getattr(row, "name", ""),
        "display_name": getattr(row, "display_name", "") or "",
        "type": mtype,
        "source": source,
        "description": getattr(row, "description", "") or "",
        "parameters": params,
        "is_default": bool(getattr(row, "is_default", False)),
        "is_builtin": is_builtin,
        "managed_by": getattr(row, "managed_by", "") or "",
        "status": getattr(row, "status", "active") or "active",
        "created_at": _iso(getattr(row, "created_at", None)),
        "updated_at": _iso(getattr(row, "updated_at", None)),
    }
    if default_for:
        out["default_for"] = list(default_for)
        out["is_default"] = True
    if creds is not None:
        out["credentials"] = creds
    if caps is not None:
        out["capabilities"] = caps
    return out
