"""对照 chat_pipeline/extract_entity.go：挂在 QUERY_UNDERSTAND 上抽实体。"""

from __future__ import annotations

from typing import Any, Callable

from ragbase.chat_pipeline.errors import PluginError
from ragbase.chat_pipeline.types import ChatManage, EventType
from ragbase.graph.config import graph_store_available, neo4j_enabled
from ragbase.graph.graphrag import extract_entities_from_query
from ragbase.services.knowledge_base import IsGraphEnabled


class PluginExtractEntity:
    def activation_events(self) -> list[str]:
        # 官方：与 QueryUnderstand 同事件
        return [EventType.QUERY_UNDERSTAND]

    def on_event(
        self,
        event_type: str,
        chat: ChatManage,
        next_fn: Callable[[], PluginError | None],
        *,
        session: Any = None,
        retrieve: Any = None,
    ) -> PluginError | None:
        _ = event_type, retrieve
        # 先跑完链上后续插件（QueryUnderstand），再抽实体——EventManager 按注册顺序
        # 我们注册时 Extract 在 QueryUnderstand 之后，故此处 next 先执行改写
        err = next_fn()
        if err is not None:
            return err

        if not neo4j_enabled() and not graph_store_available():
            return None
        if not chat.needs_retrieval():
            return None

        from ragbase.types.search_scope import build_search_targets

        targets = list(chat.search_targets or [])
        if not targets:
            targets = build_search_targets(
                knowledge_base_ids=chat.knowledge_base_ids,
                knowledge_ids=chat.knowledge_ids,
            )
            chat.search_targets = targets
        kb_ids = [t.knowledge_base_id for t in targets if t.knowledge_base_id]
        if not kb_ids or session is None:
            return None

        from ragbase.store.db import RagbaseKnowledgeBase

        enabled: list[str] = []
        for kid in kb_ids:
            kb = session.get(RagbaseKnowledgeBase, kid)
            if kb is None:
                continue
            extract = dict(getattr(kb, "extract_config", None) or {})
            if extract.get("enabled") or IsGraphEnabled(kb):
                enabled.append(kid)
        if not enabled:
            return None
        chat.entity_kb_ids = enabled

        query = (chat.rewrite_query or chat.query or "").strip()
        chat_fn = None
        mid = (chat.chat_model_id or "").strip()
        if mid and mid != "local-summary":
            try:
                from ragbase.models.runtime import get_chat
                from ragbase.services.model import ModelService

                row = ModelService(session).GetModelByID(mid)
                client = get_chat(row)

                def chat_fn(messages: list[dict[str, str]]) -> str:
                    resp = client.chat(messages, temperature=0.2, max_tokens=2048)
                    return (
                        ((resp.get("choices") or [{}])[0].get("message") or {}).get(
                            "content"
                        )
                        or ""
                    )

            except Exception:
                chat_fn = None

        chat.entity = extract_entities_from_query(query, chat_fn=chat_fn)
        return None
