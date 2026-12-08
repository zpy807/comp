"""builtin_models.yaml：UPSERT + yaml 托管漂移软删。"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.models.compat import validate_compat
from ragbase.models.crypto import encrypt_secret
from ragbase.models.ssrf import validate_model_base_url
from ragbase.models.types import MODEL_ID_MAX_LEN, MODEL_TYPES
from ragbase.store.db import RagbaseModel

_ENV_PAT = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _interp(value: Any) -> Any:
    if isinstance(value, str):

        def repl(m: re.Match[str]) -> str:
            return os.getenv(m.group(1), m.group(0))

        return _ENV_PAT.sub(repl, value)
    if isinstance(value, list):
        return [_interp(x) for x in value]
    if isinstance(value, dict):
        return {k: _interp(v) for k, v in value.items()}
    return value


def resolve_builtin_models_path(explicit: str | Path | None = None) -> Path | None:
    if explicit:
        p = Path(explicit)
        return p if p.is_file() else None
    env = (os.getenv("BUILTIN_MODELS_CONFIG") or "").strip()
    if env and Path(env).is_file():
        return Path(env)
    candidates = [
        Path.cwd() / "config" / "builtin_models.yaml",
        Path(__file__).resolve().parents[3] / "config" / "builtin_models.yaml",
        Path(__file__).resolve().parent / "data" / "builtin_models.yaml",
        Path(__file__).resolve().parents[1] / "models" / "data" / "builtin_models.yaml",
    ]
    for p in candidates:
        if p.is_file():
            return p
    return None


def parse_builtin_models_yaml(text: str) -> list[dict[str, Any]]:
    import yaml  # type: ignore

    data = yaml.safe_load(text) or {}
    rows = data.get("builtin_models") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    return [_interp(x) for x in rows if isinstance(x, dict)]


def load_builtin_models_yaml(
    session: Session,
    path: str | Path | None = None,
    *,
    tenant_id: int = 1,
) -> dict[str, Any]:
    """返回 {upserted, soft_deleted, path}。"""
    resolved = resolve_builtin_models_path(path)
    if resolved is None:
        return {"upserted": 0, "soft_deleted": 0, "path": None, "skipped": True}

    entries = parse_builtin_models_yaml(resolved.read_text(encoding="utf-8"))
    seen_ids: set[str] = set()
    upserted = 0
    for entry in entries:
        mid = str(entry.get("id") or "").strip()
        if not mid or len(mid) > MODEL_ID_MAX_LEN:
            continue
        mtype = str(entry.get("type") or "").strip()
        if mtype not in MODEL_TYPES:
            continue
        seen_ids.add(mid)
        params = dict(entry.get("parameters") or {})
        # 凭据加密
        if params.get("api_key"):
            params["api_key"] = encrypt_secret(str(params["api_key"]))
        if params.get("app_secret"):
            params["app_secret"] = encrypt_secret(str(params["app_secret"]))
        base_url = str(params.get("base_url") or "")
        ok, reason = validate_model_base_url(base_url)
        if not ok:
            raise ValueError(f"builtin model {mid}: {reason}")
        spec = params.get("spec") if isinstance(params.get("spec"), dict) else None
        if spec and isinstance(spec.get("compat"), dict):
            validate_compat(spec["compat"], model_type=mtype, api=spec.get("api"))

        is_default = bool(entry.get("is_default"))
        if is_default:
            session.query(RagbaseModel).filter(
                RagbaseModel.tenant_id == tenant_id,
                RagbaseModel.type == mtype,
                RagbaseModel.deleted_at.is_(None),
                RagbaseModel.id != mid,
            ).update({"is_default": False}, synchronize_session=False)

        row = session.get(RagbaseModel, mid)
        now = _utcnow()
        if row is None:
            row = RagbaseModel(
                id=mid,
                tenant_id=int(entry.get("tenant_id") or tenant_id),
                name=str(entry.get("name") or mid),
                display_name=str(entry.get("display_name") or entry.get("name") or mid),
                type=mtype,
                source=str(entry.get("source") or "remote"),
                description=str(entry.get("description") or ""),
                parameters=params,
                is_default=is_default,
                is_builtin=True,
                managed_by="yaml",
                status="active",
                created_at=now,
                updated_at=now,
                deleted_at=None,
            )
            session.add(row)
        else:
            # 运行时手改过的行（managed_by 非 yaml）保留，不覆盖
            if row.managed_by and row.managed_by != "yaml" and not row.is_builtin:
                continue
            row.tenant_id = int(entry.get("tenant_id") or tenant_id)
            row.name = str(entry.get("name") or mid)
            row.display_name = str(entry.get("display_name") or entry.get("name") or mid)
            row.type = mtype
            row.source = str(entry.get("source") or row.source or "remote")
            row.description = str(entry.get("description") or "")
            row.parameters = params
            row.is_default = is_default
            row.is_builtin = True
            row.managed_by = "yaml"
            row.status = "active"
            row.updated_at = now
            row.deleted_at = None
        upserted += 1

    # 漂移软删：yaml 托管但不在文件里的
    soft_deleted = 0
    q = session.query(RagbaseModel).filter(
        RagbaseModel.managed_by == "yaml",
        RagbaseModel.deleted_at.is_(None),
    )
    if seen_ids:
        q = q.filter(~RagbaseModel.id.in_(list(seen_ids)))
    for row in q.all():
        row.deleted_at = _utcnow()
        row.updated_at = _utcnow()
        soft_deleted += 1

    session.flush()
    return {
        "upserted": upserted,
        "soft_deleted": soft_deleted,
        "path": str(resolved),
        "skipped": False,
    }
