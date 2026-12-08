"""系统管理台模型目录：内置 + 部署覆盖 + 控制台覆盖。"""

from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.config.loader import get_app_config
from ragbase.models.providers.builtins import ProviderDef, builtins
from ragbase.store.db import RagbaseModelCatalogConfig

MAX_OVERLAY_BYTES = 1024 * 1024
HISTORY_LIMIT = 20
FORBIDDEN_PROVIDER_FIELDS = ("api_key", "headers", "base_url", "base_urls", "url_patterns", "auth")

# 进程内生效目录缓存（provider_id -> models）
_EFFECTIVE_MODELS: dict[str, list[dict[str, Any]]] | None = None
_EFFECTIVE_VIEWS: list[dict[str, Any]] | None = None


class CatalogVersionConflict(Exception):
    """version/baseline 与库中不一致。"""


class CatalogInvalid(Exception):
    """覆盖层校验失败。"""


def _stable_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _provider_view(p: ProviderDef) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.display_name_zh or p.display_name,
        "api": "openai-completions",
        "model_types": list(p.model_types),
        "settings": {
            "names": {"en": p.display_name, "zh": p.display_name_zh},
            "description": p.description,
            "requires_auth": p.requires_auth,
        },
        "models": [dict(m) for m in (p.models or [])],
        "model_thinking_levels": {},
        "vendor_thinking_levels": [],
    }


def builtin_provider_views() -> list[dict[str, Any]]:
    return [_provider_view(p) for p in sorted(builtins(), key=lambda x: x.id)]


def _deployment_path() -> Path | None:
    cfg = get_app_config()
    env = (cfg.models_config or os.getenv("MODELS_CONFIG") or "").strip()
    if env and Path(env).is_file():
        return Path(env)
    candidates = [
        Path.cwd() / "config" / "models.json",
        Path(__file__).resolve().parents[3] / "config" / "models.json",
        Path(__file__).resolve().parents[1] / "models" / "data" / "models.json",
    ]
    for p in candidates:
        if p.is_file():
            return p
    return None


def load_deployment_overlay_raw() -> tuple[bytes, str]:
    """返回 (原始字节, 错误信息)。文件不存在视为空覆盖。"""
    path = _deployment_path()
    if path is None:
        return b"", ""
    try:
        return path.read_bytes(), ""
    except Exception as e:
        return b"", str(e)


def _parse_overlay(raw: bytes | str | dict | None) -> dict[str, Any]:
    if raw is None or raw == b"" or raw == "":
        return {"providers": {}}
    if isinstance(raw, dict):
        return {"providers": dict((raw.get("providers") or {}))}
    if isinstance(raw, (bytes, bytearray)):
        text = bytes(raw).decode("utf-8")
    else:
        text = str(raw)
    text = text.strip()
    if not text:
        return {"providers": {}}
    data = json.loads(text)
    if not isinstance(data, dict):
        raise CatalogInvalid("catalog must be an object with providers")
    return data


def validate_console_overlay(overlay: Any) -> dict[str, Any]:
    """校验控制台覆盖层；禁止路由/凭据字段。"""
    if isinstance(overlay, (bytes, bytearray, str)):
        raw = overlay if isinstance(overlay, (bytes, bytearray)) else str(overlay).encode("utf-8")
        if len(raw) > MAX_OVERLAY_BYTES:
            raise CatalogInvalid("catalog overlay exceeds 1 MiB")
        try:
            root = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as e:
            raise CatalogInvalid(f"invalid catalog JSON: {e}") from e
    elif isinstance(overlay, dict):
        root = copy.deepcopy(overlay)
        raw = _stable_json(root).encode("utf-8")
        if len(raw) > MAX_OVERLAY_BYTES:
            raise CatalogInvalid("catalog overlay exceeds 1 MiB")
    else:
        raise CatalogInvalid("catalog must be an object with providers")

    if not isinstance(root, dict):
        raise CatalogInvalid("catalog must be an object with providers")
    root.pop("_comment", None)
    for key in list(root.keys()):
        if key != "providers":
            raise CatalogInvalid(f'unknown catalog field "{key}"')
    providers = root.get("providers")
    if not isinstance(providers, dict):
        raise CatalogInvalid("providers must be an object")

    normalized: dict[str, Any] = {}
    seen: set[str] = set()
    for pid, fields in providers.items():
        nid = str(pid or "").strip().lower()
        if not nid or not isinstance(fields, dict) or nid in seen:
            raise CatalogInvalid(f'invalid or duplicate provider "{pid}"')
        seen.add(nid)
        for field in fields:
            if field != str(field).lower():
                raise CatalogInvalid(f"provider {pid}: field names must use lowercase: {field}")
        for forbidden in FORBIDDEN_PROVIDER_FIELDS:
            if forbidden in fields:
                raise CatalogInvalid(
                    f"provider {pid}: {forbidden} must be managed in deployment "
                    "configuration or model credentials"
                )
        icon = fields.get("icon")
        if icon is not None:
            if not isinstance(icon, str) or (
                icon.strip() and not icon.strip().startswith("<svg")
            ):
                raise CatalogInvalid(f"provider {pid}: console icons must be inline SVG")
        normalized[nid] = fields
    return {"providers": normalized}


def _merge_model(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in patch.items():
        if v is None:
            continue
        if k == "thinking_levels" and isinstance(v, dict) and isinstance(out.get("thinking_levels"), dict):
            merged = dict(out["thinking_levels"])
            for lk, lv in v.items():
                if lv is None:
                    merged.pop(lk, None)
                else:
                    merged[lk] = lv
            out["thinking_levels"] = merged
        elif k == "compat" and isinstance(v, dict) and isinstance(out.get("compat"), dict):
            out["compat"] = {**out["compat"], **v}
        else:
            out[k] = copy.deepcopy(v)
    return out


def apply_overlay_to_views(
    base_views: list[dict[str, Any]], overlay: dict[str, Any]
) -> list[dict[str, Any]]:
    """把 providers 覆盖合并到目录视图（同 key 覆盖层优先）。"""
    views = [copy.deepcopy(v) for v in base_views]
    by_id = {str(v["id"]).lower(): v for v in views}
    providers = overlay.get("providers") or {}
    if not isinstance(providers, dict):
        return views

    for pid, fields in providers.items():
        nid = str(pid).strip().lower()
        if not nid or not isinstance(fields, dict):
            continue
        view = by_id.get(nid)
        if view is None:
            view = {
                "id": nid,
                "name": str(fields.get("name") or nid),
                "api": str(fields.get("api") or "openai-completions"),
                "model_types": list(fields.get("model_types") or ["KnowledgeQA"]),
                "settings": {},
                "models": [],
                "model_thinking_levels": {},
                "vendor_thinking_levels": [],
            }
            views.append(view)
            by_id[nid] = view
        if fields.get("name"):
            view["name"] = str(fields["name"])
        if fields.get("api"):
            view["api"] = str(fields["api"])
        if fields.get("model_types"):
            view["model_types"] = list(fields["model_types"])

        models = list(view.get("models") or [])
        model_index = {
            str(m.get("id") or "").lower(): i
            for i, m in enumerate(models)
            if m.get("id")
        }
        for entry in fields.get("models") or []:
            if not isinstance(entry, dict):
                continue
            mid = str(entry.get("id") or "").lower()
            if not mid:
                models.append(dict(entry))
                continue
            if mid in model_index:
                models[model_index[mid]] = _merge_model(models[model_index[mid]], entry)
            else:
                model_index[mid] = len(models)
                models.append(dict(entry))

        overrides = fields.get("model_overrides") or {}
        if isinstance(overrides, dict):
            for oid, patch in overrides.items():
                if not isinstance(patch, dict):
                    continue
                key = str(oid).lower()
                if key in model_index:
                    models[model_index[key]] = _merge_model(models[model_index[key]], patch)
        view["models"] = models

    views.sort(key=lambda v: str(v.get("id") or ""))
    return views


def compute_baseline(builtin: list[dict[str, Any]], deployment_raw: bytes) -> str:
    payload = _stable_json(builtin).encode("utf-8") + (deployment_raw or b"")
    return hashlib.sha256(payload).hexdigest()


def _ensure_row(session: Session) -> RagbaseModelCatalogConfig:
    row = session.get(RagbaseModelCatalogConfig, 1)
    if row is None:
        now = _utcnow()
        row = RagbaseModelCatalogConfig(
            id=1,
            version=0,
            overlay={"providers": {}},
            history=[],
            updated_by="",
            updated_at=now,
        )
        session.add(row)
        session.flush()
    return row


def _set_effective_cache(views: list[dict[str, Any]]) -> None:
    global _EFFECTIVE_MODELS, _EFFECTIVE_VIEWS
    _EFFECTIVE_VIEWS = views
    _EFFECTIVE_MODELS = {
        str(v["id"]).lower(): [dict(m) for m in (v.get("models") or [])] for v in views
    }


def get_effective_models(provider_id: str) -> list[dict[str, Any]] | None:
    """返回生效目录中某厂商的模型列表；未初始化则 None。"""
    if _EFFECTIVE_MODELS is None:
        return None
    return [dict(m) for m in _EFFECTIVE_MODELS.get(str(provider_id).lower(), [])]


def get_effective_views_cached() -> list[dict[str, Any]] | None:
    if _EFFECTIVE_VIEWS is None:
        return None
    return copy.deepcopy(_EFFECTIVE_VIEWS)


def reset_catalog_cache_for_tests() -> None:
    global _EFFECTIVE_MODELS, _EFFECTIVE_VIEWS
    _EFFECTIVE_MODELS = None
    _EFFECTIVE_VIEWS = None


def build_layers(session: Session | None = None) -> dict[str, Any]:
    """组装 builtin / deployment / effective 与 baseline。"""
    builtin = builtin_provider_views()
    dep_raw, dep_err = load_deployment_overlay_raw()
    try:
        dep_overlay = _parse_overlay(dep_raw) if dep_raw else {"providers": {}}
    except Exception as e:
        dep_overlay = {"providers": {}}
        dep_err = dep_err or str(e)
    deployment = apply_overlay_to_views(builtin, dep_overlay)

    admin_overlay: dict[str, Any] = {"providers": {}}
    version = 0
    history: list[dict[str, Any]] = []
    updated_by = ""
    if session is not None:
        row = _ensure_row(session)
        version = int(row.version or 0)
        admin_overlay = _parse_overlay(row.overlay)
        history = list(row.history or [])
        updated_by = row.updated_by or ""

    try:
        admin_overlay = validate_console_overlay(admin_overlay)
    except CatalogInvalid:
        # 库中坏数据仍返回，让前端能修好
        pass

    effective = apply_overlay_to_views(deployment, admin_overlay)
    baseline = compute_baseline(builtin, dep_raw)
    _set_effective_cache(effective)
    return {
        "version": version,
        "applied_version": version,
        "baseline": baseline,
        "overlay": admin_overlay,
        "history": history,
        "builtin": builtin,
        "deployment": deployment,
        "effective": effective,
        "deployment_error": dep_err or None,
        "updated_by": updated_by,
    }


def get_state(session: Session) -> dict[str, Any]:
    layers = build_layers(session)
    return {
        "version": layers["version"],
        "applied_version": layers["applied_version"],
        "baseline": layers["baseline"],
        "overlay": layers["overlay"],
        "history": layers["history"],
        "builtin": layers["builtin"],
        "deployment": layers["deployment"],
        "effective": layers["effective"],
        **({"deployment_error": layers["deployment_error"]} if layers["deployment_error"] else {}),
    }


def preview(session: Session, body: dict[str, Any]) -> dict[str, Any]:
    layers = build_layers(session)
    req_version = int(body.get("version") or 0)
    req_baseline = str(body.get("baseline") or "")
    if req_version != layers["version"] or req_baseline != layers["baseline"]:
        raise CatalogVersionConflict("model catalog changed; reload and preview again")
    overlay = validate_console_overlay(body.get("overlay") or {"providers": {}})
    effective = apply_overlay_to_views(layers["deployment"], overlay)
    out: dict[str, Any] = {
        "version": layers["version"],
        "applied_version": layers["applied_version"],
        "baseline": layers["baseline"],
        "overlay": overlay,
        "effective": effective,
    }
    if layers["deployment_error"]:
        out["deployment_error"] = layers["deployment_error"]
    return out


def publish(session: Session, body: dict[str, Any], *, updated_by: str = "system_admin") -> dict[str, Any]:
    layers = build_layers(session)
    req_version = int(body.get("version") or 0)
    req_baseline = str(body.get("baseline") or "")
    if req_version != layers["version"] or req_baseline != layers["baseline"]:
        raise CatalogVersionConflict("model catalog changed; reload and preview again")
    overlay = validate_console_overlay(body.get("overlay") or {"providers": {}})
    # 编译校验
    apply_overlay_to_views(layers["deployment"], overlay)

    row = _ensure_row(session)
    if int(row.version or 0) != req_version:
        raise CatalogVersionConflict("model catalog changed; reload and preview again")

    prev_overlay = _parse_overlay(row.overlay)
    history = list(row.history or [])
    history.insert(
        0,
        {
            "version": int(row.version or 0),
            "overlay": prev_overlay,
            "updated_by": row.updated_by or "",
            "updated_at": (row.updated_at or _utcnow()).isoformat()
            if hasattr(row.updated_at, "isoformat")
            else str(row.updated_at or ""),
        },
    )
    history = history[:HISTORY_LIMIT]
    now = _utcnow()
    row.version = int(row.version or 0) + 1
    row.overlay = overlay
    row.history = history
    row.updated_by = updated_by
    row.updated_at = now
    session.flush()
    return get_state(session)


def ensure_effective_loaded(session: Session | None = None) -> None:
    """保证 resolve/list_providers 能读到生效目录。"""
    if _EFFECTIVE_MODELS is not None:
        return
    if session is not None:
        build_layers(session)
    else:
        # 无会话时仅用 builtin+deployment
        build_layers(None)
