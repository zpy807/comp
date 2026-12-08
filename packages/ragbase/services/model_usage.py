"""模型引用统计：哪些资源正在使用某个模型（删除守卫用，非 token 计费）。"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ragbase.store.db import RagbaseAgent, RagbaseKnowledgeBase

MODEL_USAGE_LIST_LIMIT = 50


class ModelUsageService:
    def __init__(self, session: Session):
        self.session = session

    def ListByModelID(self, model_id: str, *, tenant_id: int | None = None) -> dict[str, Any]:
        mid = (model_id or "").strip()
        kbs: list[dict[str, Any]] = []
        agents: list[dict[str, Any]] = []
        if not mid:
            return {
                "knowledge_bases": [],
                "agents": [],
                "knowledge_base_total": 0,
                "agent_total": 0,
                "long_term_memory": {"bindings": []},
            }
        q = self.session.query(RagbaseKnowledgeBase).filter(RagbaseKnowledgeBase.deleted_at.is_(None))
        if tenant_id is not None:
            q = q.filter_by(tenant_id=tenant_id)
        for kb in q.all():
            bindings = []
            candidates = (
                ("embedding_model_id", getattr(kb, "embedding_model_id", None)),
                ("summary_model_id", getattr(kb, "summary_model_id", None)),
                (
                    "vlm_model_id",
                    getattr(kb, "vlm_model_id", None)
                    or (getattr(kb, "vlm_config", None) or {}).get("model_id"),
                ),
                (
                    "image_processing_config.model_id",
                    (getattr(kb, "image_processing_config", None) or {}).get("model_id"),
                ),
                (
                    "asr_config.model_id",
                    (getattr(kb, "asr_config", None) or {}).get("model_id"),
                ),
                (
                    "wiki_config.synthesis_model_id",
                    (getattr(kb, "wiki_config", None) or {}).get("synthesis_model_id"),
                ),
                (
                    "auto_tag_config.model_id",
                    (getattr(kb, "auto_tag_config", None) or {}).get("model_id"),
                ),
            )
            for field, path in candidates:
                if path and str(path) == mid:
                    bindings.append(field)
            if bindings:
                kbs.append({"id": kb.id, "name": kb.name, "bindings": bindings})

        aq = self.session.query(RagbaseAgent)
        if tenant_id is not None and hasattr(RagbaseAgent, "tenant_id"):
            aq = aq.filter_by(tenant_id=tenant_id)
        for ag in aq.all():
            cfg = dict(getattr(ag, "config", None) or {})
            bindings = []
            for field in (
                "model_id",
                "rerank_model_id",
                "vlm_model_id",
                "asr_model_id",
                "query_understand_model_id",
            ):
                if str(cfg.get(field) or "") == mid:
                    bindings.append(field)
            follow = ((cfg.get("question_suggestions") or {}).get("follow_ups") or {}).get("model_id")
            if follow and str(follow) == mid:
                bindings.append("question_suggestions.follow_ups.model_id")
            if bindings:
                agents.append({"id": ag.id, "name": getattr(ag, "name", "") or ag.id, "bindings": bindings})

        memory_bindings = []
        # 租户 memory_config 若存在于 KB settings / 系统配置，可扩展；此处保持结构
        return {
            "knowledge_bases": kbs[:MODEL_USAGE_LIST_LIMIT],
            "agents": agents[:MODEL_USAGE_LIST_LIMIT],
            "knowledge_base_total": len(kbs),
            "agent_total": len(agents),
            "long_term_memory": {"bindings": memory_bindings},
        }
