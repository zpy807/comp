"""模型 CRUD / 凭据 / 删除护栏 / 种子内置，对齐 WeKnora modelService。"""

from __future__ import annotations

import threading
from typing import Any, Callable

from sqlalchemy.orm import Session

from common.models import _utcnow
from weknora.models.compat import validate_compat
from weknora.models.crypto import decrypt_secret, encrypt_secret
from weknora.models.dto import model_to_response
from weknora.models.ssrf import validate_model_base_url
from weknora.models.types import (
    DEFAULT_SLOT_TYPES,
    MODEL_DISPLAY_NAME_MAX_LEN,
    MODEL_ID_MAX_LEN,
    MODEL_TYPES,
    MODEL_USAGE_LIST_LIMIT,
    ModelInUseError,
    ModelUsageDetails,
    ModelUsageMemory,
    ModelUsageResource,
)
from weknora.services.util import new_id
from weknora.store.db import WekAgent, WekKnowledgeBase, WekModel, WekTenantKV

# 进程内缓存；落库后以 wek_tenant_kv 为准
_DEFAULT_SETTINGS: dict[int, dict[str, str]] = {}
_MEMORY_CONFIG: dict[int, dict[str, Any]] = {}
_MEMORY_AGENTS: dict[str, dict[str, Any]] = {}

SessionFactory = Callable[[], Any]

_KV_DEFAULT_SETTINGS = "default-settings"
_KV_MEMORY_CONFIG = "memory-config"


def _kv_get(session: Session | None, tenant_id: int, key: str) -> dict[str, Any] | None:
    if session is None:
        return None
    row = session.get(WekTenantKV, {"tenant_id": tenant_id, "key": key})
    if row is None:
        return None
    val = row.value
    return dict(val) if isinstance(val, dict) else None


def _kv_put(session: Session | None, tenant_id: int, key: str, value: dict[str, Any]) -> None:
    if session is None:
        return
    row = session.get(WekTenantKV, {"tenant_id": tenant_id, "key": key})
    if row is None:
        session.add(
            WekTenantKV(
                tenant_id=tenant_id, key=key, value=dict(value), updated_at=_utcnow()
            )
        )
    else:
        row.value = dict(value)
        row.updated_at = _utcnow()


def get_memory_config(tenant_id: int = 1, *, session: Session | None = None) -> dict[str, Any]:
    base = {
        "enabled": False,
        "write_mode": "explicit_only",
        "extract_model_id": "",
        "max_items": 200,
        "extract_delay_seconds": 30,
        "extract_min_interval_seconds": 60,
        "extract_instructions": "",
        "interest_threshold": 3,
        "retrieval_conditioning": True,
        "embedding_model_id": "",
        "vector_recall": True,
    }
    stored = _kv_get(session, tenant_id, _KV_MEMORY_CONFIG)
    if stored:
        base.update(stored)
        _MEMORY_CONFIG[tenant_id] = dict(base)
    else:
        base.update(_MEMORY_CONFIG.get(tenant_id) or {})
    return base


def set_memory_config(
    tenant_id: int, body: dict[str, Any], *, session: Session | None = None
) -> dict[str, Any]:
    cur = get_memory_config(tenant_id, session=session)
    for k in cur:
        if k in body:
            cur[k] = body[k]
    cur["enabled"] = bool(cur.get("enabled"))
    cur["retrieval_conditioning"] = bool(cur.get("retrieval_conditioning"))
    cur["vector_recall"] = bool(cur.get("vector_recall"))
    cur["extract_model_id"] = str(cur.get("extract_model_id") or "")
    cur["embedding_model_id"] = str(cur.get("embedding_model_id") or "")
    cur["write_mode"] = str(cur.get("write_mode") or "explicit_only")
    _MEMORY_CONFIG[tenant_id] = cur
    _kv_put(session, tenant_id, _KV_MEMORY_CONFIG, cur)
    return cur


def reset_memory_config_for_tests() -> None:
    _MEMORY_CONFIG.clear()


def register_memory_agent(agent: dict[str, Any]) -> None:
    aid = str(agent.get("id") or "")
    if aid:
        _MEMORY_AGENTS[aid] = agent


def unregister_memory_agent(agent_id: str) -> None:
    _MEMORY_AGENTS.pop(agent_id, None)


def reset_memory_agents_for_tests() -> None:
    _MEMORY_AGENTS.clear()


def get_default_settings(tenant_id: int = 1, *, session: Session | None = None) -> dict[str, str]:
    base = {
        "chat_model_id": "",
        "utility_model_id": "",
        "embedding_model_id": "",
        "rerank_model_id": "",
        "vlm_model_id": "",
        "asr_model_id": "",
    }
    stored = _kv_get(session, tenant_id, _KV_DEFAULT_SETTINGS)
    if stored:
        base.update({k: str(stored.get(k) or "") for k in base})
        _DEFAULT_SETTINGS[tenant_id] = dict(base)
    else:
        base.update(_DEFAULT_SETTINGS.get(tenant_id) or {})
    return base


def set_default_settings(
    tenant_id: int,
    body: dict[str, Any],
    *,
    session: Session | None = None,
) -> dict[str, str]:
    """写入空间默认模型；新选中的 id 必须存在且类型匹配（对齐 Go updateTenantDefaultSettings）。"""
    cur = get_default_settings(tenant_id, session=session)
    slot_types = {
        "chat_model_id": "KnowledgeQA",
        "utility_model_id": "KnowledgeQA",
        "embedding_model_id": "Embedding",
        "rerank_model_id": "Rerank",
        "vlm_model_id": "VLLM",
        "asr_model_id": "ASR",
    }
    next_cfg = dict(cur)
    for k in cur:
        if k not in body:
            continue
        next_cfg[k] = str(body.get(k) or "")

    if session is not None:
        for field, want_type in slot_types.items():
            mid = next_cfg.get(field) or ""
            prev = cur.get(field) or ""
            if not mid or mid == prev:
                continue
            row = session.get(WekModel, mid)
            if row is None or row.deleted_at is not None:
                raise ValueError(f"{field}: model not found")
            ok_type = row.type == want_type
            if field == "vlm_model_id" and row.type == "KnowledgeQA":
                params = row.parameters or {}
                ok_type = bool(params.get("supports_vision"))
            if not ok_type:
                raise ValueError(f"{field} must be a {want_type} model")
            if (row.status or "") != "active":
                raise ValueError(f"{field}: model is not active")

    _DEFAULT_SETTINGS[tenant_id] = next_cfg
    _kv_put(session, tenant_id, _KV_DEFAULT_SETTINGS, next_cfg)
    return next_cfg


def reset_default_settings_for_tests() -> None:
    _DEFAULT_SETTINGS.clear()

def _normalize_parameters(raw: dict[str, Any] | None, *, keep_secrets: bool = True) -> dict[str, Any]:
    src = dict(raw or {})
    out: dict[str, Any] = {
        "base_url": str(src.get("base_url") or "").rstrip("/"),
        "interface_type": str(src.get("interface_type") or ""),
        "provider": str(src.get("provider") or ""),
        "embedding_parameters": dict(src.get("embedding_parameters") or {}),
        "parameter_size": str(src.get("parameter_size") or ""),
        "extra_config": {str(k): str(v) for k, v in dict(src.get("extra_config") or {}).items()},
        "custom_headers": {
            str(k): str(v) for k, v in dict(src.get("custom_headers") or {}).items()
        },
        "supports_vision": bool(src.get("supports_vision")),
        "context_window": int(src.get("context_window") or 0),
        "max_output_tokens": int(src.get("max_output_tokens") or 0),
        "max_concurrency": int(src.get("max_concurrency") or 0),
        "app_id": str(src.get("app_id") or ""),
    }
    if src.get("spec") is not None:
        out["spec"] = src["spec"]
    if keep_secrets:
        if "api_key" in src and src.get("api_key") is not None:
            key = str(src.get("api_key") or "")
            out["api_key"] = encrypt_secret(key) if key else ""
        if "app_secret" in src and src.get("app_secret") is not None:
            sec = str(src.get("app_secret") or "")
            out["app_secret"] = encrypt_secret(sec) if sec else ""
    return out


def _validate_params(params: dict[str, Any], model_type: str, source: str) -> None:
    base_url = str(params.get("base_url") or "")
    ok, reason = validate_model_base_url(base_url)
    if not ok:
        raise ValueError(reason)
    if source == "remote" and model_type != "KnowledgeQA":
        # generic remote embedding/rerank 通常需要 base_url；local 不需要
        pass
    if source == "remote" and (params.get("provider") or "") == "generic" and not base_url:
        # 自定义厂商必须填地址（对齐 Go generic Validate）
        if model_type in MODEL_TYPES:
            raise ValueError("base_url required for generic provider")
    spec = params.get("spec")
    if isinstance(spec, dict) and isinstance(spec.get("compat"), dict):
        validate_compat(spec["compat"], model_type=model_type, api=spec.get("api"))


def _json_get(cfg: Any, *keys: str) -> Any:
    cur = cfg
    for k in keys:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(k)
    return cur


def _kb_usage_bindings(kb: WekKnowledgeBase, model_id: str) -> list[str]:
    bindings: list[str] = []
    if (kb.embedding_model_id or "") == model_id:
        bindings.append("embedding_model")
    if (kb.summary_model_id or "") == model_id:
        bindings.append("summary_model")
    if (kb.vlm_model_id or "") == model_id:
        bindings.append("vlm_model")
    qg = kb.question_generation_config or {}
    if isinstance(qg, dict) and str(qg.get("model_id") or "") == model_id:
        bindings.append("question_model")
    img = kb.image_processing_config or {}
    if isinstance(img, dict) and str(img.get("model_id") or "") == model_id:
        bindings.append("image_processing_model")
    vlm = kb.vlm_config or {}
    if isinstance(vlm, dict) and str(vlm.get("model_id") or "") == model_id:
        if "vlm_model" not in bindings:
            bindings.append("vlm_model")
    asr = kb.asr_config or {}
    if isinstance(asr, dict) and str(asr.get("model_id") or "") == model_id:
        bindings.append("asr_model")
    wiki = kb.wiki_config or {}
    if isinstance(wiki, dict) and str(wiki.get("synthesis_model_id") or "") == model_id:
        bindings.append("wiki_synthesis_model")
    tag = kb.auto_tag_config or {}
    if isinstance(tag, dict) and str(tag.get("model_id") or "") == model_id:
        bindings.append("auto_tag_model")
    return bindings


def _agent_usage_bindings(config: dict[str, Any] | None, model_id: str) -> list[str]:
    cfg = config or {}
    bindings: list[str] = []
    if str(cfg.get("model_id") or cfg.get("chat_model") or "") == model_id:
        bindings.append("chat_model")
    if str(cfg.get("rerank_model_id") or cfg.get("rerank_model") or "") == model_id:
        bindings.append("rerank_model")
    if str(cfg.get("vlm_model_id") or cfg.get("vlm_model") or "") == model_id:
        bindings.append("vlm_model")
    if str(cfg.get("asr_model_id") or cfg.get("asr_model") or "") == model_id:
        bindings.append("asr_model")
    if str(cfg.get("query_understand_model_id") or cfg.get("query_understand_model") or "") == model_id:
        bindings.append("query_understand_model")
    follow = _json_get(cfg, "question_suggestions", "follow_ups", "model_id")
    if follow is None:
        follow = cfg.get("follow_up_model") or cfg.get("follow_up_model_id")
    if str(follow or "") == model_id:
        bindings.append("follow_up_model")
    return bindings


def _usage_message(details: ModelUsageDetails) -> str:
    parts: list[str] = []
    if details.knowledge_base_total:
        parts.append(f"{details.knowledge_base_total} knowledge base(s)")
    if details.agent_total:
        parts.append(f"{details.agent_total} agent(s)")
    if details.long_term_memory.bindings:
        parts.append("long-term memory")
    joined = " and ".join(parts) if parts else "resources"
    return (
        f"model is used by {joined}; "
        "reconfigure or remove those references before deleting"
    )


class ModelService:
    def __init__(self, session: Session, session_factory: SessionFactory | None = None):
        self.session = session
        self.session_factory = session_factory

    def EnsureSeedBuiltins(self, tenant_id: int = 1) -> None:
        """空库时种入三个本地内置模型，保证离线测试可用。"""
        existing = (
            self.session.query(WekModel)
            .filter(WekModel.deleted_at.is_(None))
            .limit(1)
            .first()
        )
        if existing is not None:
            return
        seeds = [
            ("local-summary", "Local Summary", "KnowledgeQA"),
            ("local-embedding", "Local Embedding", "Embedding"),
            ("local-rerank", "Local Rerank", "Rerank"),
        ]
        now = _utcnow()
        for mid, dname, mtype in seeds:
            self.session.add(
                WekModel(
                    id=mid,
                    tenant_id=tenant_id,
                    name=mid,
                    display_name=dname,
                    type=mtype,
                    source="local",
                    description="seed builtin for offline tests",
                    parameters={
                        "provider": "generic",
                        "embedding_parameters": {"dimension": 64}
                        if mtype == "Embedding"
                        else {},
                    },
                    is_default=True,
                    is_builtin=True,
                    managed_by="",
                    status="active",
                    created_at=now,
                    updated_at=now,
                )
            )
        self.session.flush()

    def _get_row(self, model_id: str, *, include_inactive: bool = False) -> WekModel:
        row = self.session.get(WekModel, model_id)
        if row is None or row.deleted_at is not None:
            raise ValueError("model not found")
        if not include_inactive and row.status != "active":
            raise ValueError("model not active")
        return row

    def GetModelByID(self, model_id: str) -> WekModel:
        # 详情需能看到 downloading / download_failed，否则前端无法轮询拉取结果
        return self._get_row(model_id, include_inactive=True)

    def ListModels(
        self,
        tenant_id: int = 1,
        *,
        model_type: str | None = None,
        include_builtin: bool = True,
    ) -> list[WekModel]:
        self.EnsureSeedBuiltins(tenant_id)
        q = self.session.query(WekModel).filter(WekModel.deleted_at.is_(None))
        if include_builtin:
            q = q.filter((WekModel.tenant_id == tenant_id) | (WekModel.is_builtin.is_(True)))
        else:
            q = q.filter(WekModel.tenant_id == tenant_id)
        if model_type:
            q = q.filter(WekModel.type == model_type)
        return q.order_by(WekModel.created_at.asc()).all()

    def CreateModel(self, body: dict[str, Any], *, tenant_id: int = 1) -> WekModel:
        self.EnsureSeedBuiltins(tenant_id)
        name = str(body.get("name") or "").strip()
        mtype = str(body.get("type") or "").strip()
        source = str(body.get("source") or "remote").strip() or "remote"
        if not name:
            raise ValueError("name required")
        if mtype not in MODEL_TYPES:
            raise ValueError(f"invalid type: {mtype}")
        display_name = str(body.get("display_name") or name)[:MODEL_DISPLAY_NAME_MAX_LEN]
        mid = str(body.get("id") or new_id())[:MODEL_ID_MAX_LEN]
        # 创建时忽略 body 里的凭据以外：允许带 api_key 写入，但 update 不走这条
        params = _normalize_parameters(body.get("parameters") or {}, keep_secrets=True)
        _validate_params(params, mtype, source)

        is_default = bool(body.get("is_default"))
        if is_default:
            self._clear_default(tenant_id, mtype)

        # 本地源先落 downloading，后台拉 Ollama；远程直接 active
        status = "downloading" if source == "local" else "active"
        now = _utcnow()
        row = WekModel(
            id=mid,
            tenant_id=tenant_id,
            name=name,
            display_name=display_name,
            type=mtype,
            source=source,
            description=str(body.get("description") or ""),
            parameters=params,
            is_default=is_default,
            is_builtin=False,
            managed_by="",
            status=status,
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        self.session.flush()
        return row

    def CopyModel(self, model_id: str, display_name: str, *, tenant_id: int = 1) -> WekModel:
        src = self._get_row(model_id, include_inactive=True)
        if src.is_builtin:
            raise ValueError("cannot copy builtin model")
        name = (display_name or "").strip()
        if not name:
            raise ValueError("display_name required")
        now = _utcnow()
        status = "downloading" if (src.source or "") == "local" else "active"
        row = WekModel(
            id=new_id()[:MODEL_ID_MAX_LEN],
            tenant_id=tenant_id,
            name=src.name,
            display_name=name[:MODEL_DISPLAY_NAME_MAX_LEN],
            type=src.type,
            source=src.source,
            description=src.description or "",
            parameters=dict(src.parameters or {}),
            is_default=False,
            is_builtin=False,
            managed_by="",
            status=status,
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        self.session.flush()
        return row

    def ScheduleLocalPull(self, model_id: str, model_name: str) -> None:
        """提交事务后再调用，避免后台线程读不到未提交行。"""
        self._spawn_ollama_pull(model_id, model_name)

    def _spawn_ollama_pull(self, model_id: str, model_name: str) -> None:
        """后台线程拉取本地模型；新开会话写回状态。"""
        factory = self.session_factory
        if factory is None:
            return

        def _run() -> None:
            from weknora.models.runtime.ollama_client import pull_model

            err: str | None = None
            try:
                pull_model(model_name)
            except Exception as e:
                err = str(e)[:500]
            try:
                with factory() as session:
                    row = session.get(WekModel, model_id)
                    if row is None or row.deleted_at is not None:
                        return
                    if err:
                        row.status = "download_failed"
                        params = dict(row.parameters or {})
                        extra = dict(params.get("extra_config") or {})
                        extra["download_error"] = err
                        params["extra_config"] = extra
                        row.parameters = params
                    else:
                        row.status = "active"
                    row.updated_at = _utcnow()
                    session.commit()
            except Exception:
                pass

        threading.Thread(target=_run, daemon=True).start()

    def UpdateModel(self, model_id: str, body: dict[str, Any]) -> WekModel:
        row = self._get_row(model_id, include_inactive=True)
        if row.is_builtin:
            raise ValueError("builtin model requires system admin; update blocked in scope A")
        if "name" in body and body["name"] is not None:
            row.name = str(body["name"]).strip() or row.name
        if "display_name" in body and body["display_name"] is not None:
            row.display_name = str(body["display_name"])[:MODEL_DISPLAY_NAME_MAX_LEN]
        if "description" in body and body["description"] is not None:
            row.description = str(body["description"])
        if "source" in body and body["source"] is not None:
            row.source = str(body["source"]).strip() or row.source
        if "type" in body and body["type"] is not None:
            t = str(body["type"]).strip()
            if t not in MODEL_TYPES:
                raise ValueError(f"invalid type: {t}")
            row.type = t
        if "parameters" in body and body["parameters"] is not None:
            incoming = dict(body["parameters"] or {})
            # 更新时忽略 api_key / app_secret（走 credentials 子资源）
            incoming.pop("api_key", None)
            incoming.pop("app_secret", None)
            merged = dict(row.parameters or {})
            normalized = _normalize_parameters(incoming, keep_secrets=False)
            # 保留原凭据
            if "api_key" in merged:
                normalized["api_key"] = merged["api_key"]
            if "app_secret" in merged:
                normalized["app_secret"] = merged["app_secret"]
            # 合并非空 extra
            old_extra = dict(merged.get("extra_config") or {})
            new_extra = dict(normalized.get("extra_config") or {})
            for k, v in old_extra.items():
                if k not in new_extra or not str(new_extra.get(k) or "").strip():
                    new_extra[k] = v
            normalized["extra_config"] = new_extra
            _validate_params(normalized, row.type, row.source)
            row.parameters = normalized
        if body.get("is_default"):
            self._clear_default(row.tenant_id, row.type, except_id=row.id)
            row.is_default = True
        row.managed_by = ""
        row.updated_at = _utcnow()
        self.session.flush()
        return row

    def PatchModel(self, model_id: str, body: dict[str, Any]) -> WekModel:
        row = self._get_row(model_id, include_inactive=True)
        if "display_name" in body and body["display_name"] is not None:
            row.display_name = str(body["display_name"])[:MODEL_DISPLAY_NAME_MAX_LEN]
        if "description" in body and body["description"] is not None:
            row.description = str(body["description"])
        row.updated_at = _utcnow()
        self.session.flush()
        return row

    def UpdateModelCredentials(self, model_id: str, body: dict[str, Any]) -> dict[str, Any]:
        row = self._get_row(model_id, include_inactive=True)
        params = dict(row.parameters or {})
        fields: dict[str, Any] = {}
        if "api_key" in body and body["api_key"] is not None:
            key = str(body.get("api_key") or "")
            params["api_key"] = encrypt_secret(key) if key else ""
            fields["api_key"] = {"configured": bool(key)}
        if "app_secret" in body and body["app_secret"] is not None:
            sec = str(body.get("app_secret") or "")
            params["app_secret"] = encrypt_secret(sec) if sec else ""
            fields["app_secret"] = {"configured": bool(sec)}
        row.parameters = params
        row.managed_by = ""
        row.updated_at = _utcnow()
        self.session.flush()
        # 补全未改字段的 configured
        if "api_key" not in fields:
            fields["api_key"] = {
                "configured": bool(decrypt_secret(str(params.get("api_key") or "")))
            }
        if "app_secret" not in fields:
            fields["app_secret"] = {
                "configured": bool(decrypt_secret(str(params.get("app_secret") or "")))
            }
        return {"fields": fields}

    def ClearModelCredential(self, model_id: str, field: str) -> None:
        row = self._get_row(model_id, include_inactive=True)
        field = (field or "").strip()
        if field not in ("api_key", "app_secret"):
            raise ValueError("field must be api_key or app_secret")
        params = dict(row.parameters or {})
        params[field] = ""
        row.parameters = params
        row.managed_by = ""
        row.updated_at = _utcnow()
        self.session.flush()

    def DeleteModel(self, model_id: str) -> None:
        row = self._get_row(model_id, include_inactive=True)
        if row.is_builtin:
            raise ValueError("cannot delete builtin model")
        usage = self.GetModelUsageDetails(model_id)
        if usage.in_use():
            raise ModelInUseError(_usage_message(usage), usage)
        row.deleted_at = _utcnow()
        row.updated_at = _utcnow()
        self.session.flush()

    def GetModelUsageDetails(self, model_id: str) -> ModelUsageDetails:
        kbs = (
            self.session.query(WekKnowledgeBase)
            .filter(WekKnowledgeBase.deleted_at.is_(None))
            .all()
        )
        kb_resources: list[ModelUsageResource] = []
        for kb in kbs:
            bindings = _kb_usage_bindings(kb, model_id)
            if bindings:
                kb_resources.append(
                    ModelUsageResource(id=kb.id, name=kb.name or kb.id, bindings=bindings)
                )

        agent_resources: list[ModelUsageResource] = []
        seen_agent_ids: set[str] = set()
        db_agents = (
            self.session.query(WekAgent).filter(WekAgent.deleted_at.is_(None)).all()
        )
        for agent in db_agents:
            bindings = _agent_usage_bindings(agent.config if isinstance(agent.config, dict) else {}, model_id)
            if bindings:
                seen_agent_ids.add(agent.id)
                agent_resources.append(
                    ModelUsageResource(id=agent.id, name=agent.name or agent.id, bindings=bindings)
                )
        for aid, agent in _MEMORY_AGENTS.items():
            if aid in seen_agent_ids:
                continue
            if agent.get("deleted_at"):
                continue
            cfg = agent.get("config") if isinstance(agent.get("config"), dict) else {}
            bindings = _agent_usage_bindings(cfg, model_id)
            if bindings:
                agent_resources.append(
                    ModelUsageResource(
                        id=str(agent.get("id") or aid),
                        name=str(agent.get("name") or aid),
                        bindings=bindings,
                    )
                )

        mem = get_memory_config(1, session=self.session)
        mem_bindings: list[str] = []
        if str(mem.get("embedding_model_id") or "") == model_id:
            mem_bindings.append("embedding_model")
        if str(mem.get("extract_model_id") or "") == model_id:
            mem_bindings.append("extract_model")

        return ModelUsageDetails(
            knowledge_bases=kb_resources[:MODEL_USAGE_LIST_LIMIT],
            agents=agent_resources[:MODEL_USAGE_LIST_LIMIT],
            long_term_memory=ModelUsageMemory(bindings=mem_bindings),
            knowledge_base_total=len(kb_resources),
            agent_total=len(agent_resources),
        )

    def RequireModelType(self, model_id: str, want: str, field: str = "model_id") -> WekModel:
        if not model_id:
            raise ValueError(f"{field} required")
        row = self.GetModelByID(model_id)
        if row.type != want:
            # VLM 槽位可接受带视觉的 KnowledgeQA
            if want == "VLLM" and row.type == "KnowledgeQA":
                params = row.parameters or {}
                if params.get("supports_vision"):
                    return row
            raise ValueError(f"{field} must be type {want}")
        return row

    def ApplyDefaultsProjection(self, rows: list[WekModel], tenant_id: int = 1) -> list[dict[str, Any]]:
        settings = get_default_settings(tenant_id)
        id_to_slots: dict[str, list[str]] = {}
        slot_labels = {
            "chat_model_id": "KnowledgeQA",
            "utility_model_id": "Utility",
            "embedding_model_id": "Embedding",
            "rerank_model_id": "Rerank",
            "vlm_model_id": "VLLM",
            "asr_model_id": "ASR",
        }
        for slot, mid in settings.items():
            if mid:
                id_to_slots.setdefault(mid, []).append(slot_labels.get(slot, slot))
        out = []
        for row in rows:
            df = id_to_slots.get(row.id) or []
            # 行上 is_default 也投影
            if row.is_default and row.type not in df:
                df = [row.type] + df
            out.append(model_to_response(row, default_for=df or None))
        return out

    def PutTenantDefaults(self, body: dict[str, Any], *, tenant_id: int = 1) -> dict[str, str]:
        cur = get_default_settings(tenant_id, session=self.session)
        for slot, allowed in DEFAULT_SLOT_TYPES.items():
            if slot not in body:
                continue
            mid = str(body.get(slot) or "").strip()
            if not mid:
                cur[slot] = ""
                continue
            if mid == cur.get(slot):
                continue
            row = self.GetModelByID(mid)
            if row.type not in allowed:
                if not (
                    slot == "vlm_model_id"
                    and row.type == "KnowledgeQA"
                    and (row.parameters or {}).get("supports_vision")
                ):
                    raise ValueError(f"{slot} type mismatch: got {row.type}")
            if row.status != "active":
                raise ValueError(f"{slot} model not active")
            cur[slot] = mid
        return set_default_settings(tenant_id, cur, session=self.session)

    def _clear_default(self, tenant_id: int, mtype: str, except_id: str | None = None) -> None:
        q = self.session.query(WekModel).filter(
            WekModel.tenant_id == tenant_id,
            WekModel.type == mtype,
            WekModel.deleted_at.is_(None),
            WekModel.is_default.is_(True),
        )
        if except_id:
            q = q.filter(WekModel.id != except_id)
        q.update({"is_default": False}, synchronize_session=False)

    def TemporaryModelFromTestRequest(self, body: dict[str, Any]) -> WekModel:
        """连接测试用临时行，不落库。"""
        model_id = str(body.get("modelId") or body.get("model_id") or "").strip()
        params: dict[str, Any] = {
            "base_url": str(body.get("baseUrl") or body.get("base_url") or ""),
            "provider": str(body.get("provider") or ""),
            "api_key": str(body.get("apiKey") or body.get("api_key") or ""),
            "app_secret": str(body.get("appSecret") or body.get("app_secret") or ""),
            "extra_config": dict(body.get("extraConfig") or body.get("extra_config") or {}),
            "custom_headers": dict(body.get("customHeaders") or body.get("custom_headers") or {}),
            "embedding_parameters": {
                "dimension": int(body.get("dimension") or 0),
            },
            "spec": body.get("spec"),
        }
        if model_id:
            try:
                stored = self._get_row(model_id, include_inactive=True)
                stored_p = dict(stored.parameters or {})
                if not params["api_key"]:
                    params["api_key"] = decrypt_secret(str(stored_p.get("api_key") or ""))
                if not params["app_secret"]:
                    params["app_secret"] = decrypt_secret(str(stored_p.get("app_secret") or ""))
                if not params["base_url"]:
                    params["base_url"] = stored_p.get("base_url") or ""
                if not params["provider"]:
                    params["provider"] = stored_p.get("provider") or ""
                if not params.get("spec") and stored_p.get("spec"):
                    params["spec"] = stored_p.get("spec")
                name = str(body.get("modelName") or body.get("model_name") or stored.name)
                mtype = str(body.get("type") or stored.type)
                source = str(body.get("source") or stored.source)
            except ValueError:
                name = str(body.get("modelName") or body.get("model_name") or "")
                mtype = str(body.get("type") or "KnowledgeQA")
                source = str(body.get("source") or "remote")
        else:
            name = str(body.get("modelName") or body.get("model_name") or "")
            mtype = str(body.get("type") or "KnowledgeQA")
            source = str(body.get("source") or "remote")
        if not name:
            raise ValueError("modelName required")
        # 明文给 runtime，不加密
        return WekModel(
            id=model_id or "tmp-test",
            tenant_id=1,
            name=name,
            display_name=name,
            type=mtype,
            source=source,
            description="",
            parameters=params,
            is_default=False,
            is_builtin=False,
            managed_by="",
            status="active",
        )
