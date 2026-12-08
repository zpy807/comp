"""对照 chat_pipeline/search_entity.go。"""

from __future__ import annotations

from typing import Any, Callable

from ragbase.chat_pipeline.errors import ErrSearchNothing, PluginError
from ragbase.chat_pipeline.types import ChatManage, EventType
from ragbase.graph.graphrag import search_entities_into_hits
from ragbase.types.search_scope import SEARCH_TARGET_KB, SEARCH_TARGET_KNOWLEDGE

# 官方 MatchTypeGraph；merge 里用字符串/常量识别
MATCH_TYPE_GRAPH = "graph"
_MAX_ENTITY_CHUNKS = 30


def _entity_chunk_in_scope(chunk: Any, targets: list) -> bool:
    kb_id = getattr(chunk, "knowledge_base_id", "") or ""
    kid = getattr(chunk, "knowledge_id", "") or ""
    tag_id = ""
    meta = getattr(chunk, "metadata", None) or {}
    if isinstance(meta, dict):
        tag_id = str(meta.get("tag_id") or "")
    for t in targets or []:
        if not t or t.knowledge_base_id != kb_id:
            continue
        if t.type == SEARCH_TARGET_KB:
            pass
        elif t.type == SEARCH_TARGET_KNOWLEDGE:
            if kid not in (t.knowledge_ids or []):
                continue
        else:
            continue
        if not t.tag_ids or tag_id in t.tag_ids:
            return True
    return False


class PluginSearchEntity:
    def activation_events(self) -> list[str]:
        return [EventType.ENTITY_SEARCH]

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
        entities = [e for e in (chat.entity or []) if e]
        if not entities:
            return next_fn()

        enabled = set(chat.entity_kb_ids or [])
        if not enabled:
            return next_fn()

        # 按 SearchTargets ∩ 图谱库 建命名空间
        kb_ids: list[str] = []
        knowledge_ids: list[str] = []
        for t in chat.search_targets or []:
            if not t or t.knowledge_base_id not in enabled:
                continue
            if t.type == SEARCH_TARGET_KB:
                kb_ids.append(t.knowledge_base_id)
            elif t.type == SEARCH_TARGET_KNOWLEDGE:
                kb_ids.append(t.knowledge_base_id)
                knowledge_ids.extend(t.knowledge_ids or [])
        kb_ids = list(dict.fromkeys(kb_ids))
        if not kb_ids:
            return next_fn()

        out = search_entities_into_hits(
            knowledge_base_ids=kb_ids,
            entities=entities,
            session=session,
            knowledge_ids=knowledge_ids or None,
        )
        chat.graph_result = {
            "nodes": out.get("nodes") or [],
            "relations": out.get("relations") or [],
        }

        seen = {str(h.get("id") or "") for h in chat.search_result}
        chunk_ids: list[str] = []
        for n in out.get("nodes") or []:
            for cid in n.get("chunks") or []:
                if not cid or cid in seen or cid in chunk_ids:
                    continue
                chunk_ids.append(cid)
                if len(chunk_ids) >= _MAX_ENTITY_CHUNKS:
                    break
            if len(chunk_ids) >= _MAX_ENTITY_CHUNKS:
                break

        if not chunk_ids:
            return next_fn()

        from ragbase.services.chunk import ChunkService
        from ragbase.store.db import RagbaseKnowledge

        if session is None:
            return next_fn()

        chunks = ChunkService(session).ListChunksByIDOnly(chunk_ids)
        entity_hits: list[dict[str, Any]] = []
        for ch in chunks:
            if not getattr(ch, "is_enabled", True):
                continue
            if ch.knowledge_base_id not in enabled:
                continue
            if not _entity_chunk_in_scope(ch, chat.search_targets):
                continue
            kn = session.get(RagbaseKnowledge, ch.knowledge_id)
            if kn is None or getattr(kn, "deleted_at", None) is not None:
                continue
            entity_hits.append(
                {
                    "id": ch.id,
                    "chunk_id": ch.id,
                    "content": ch.content or "",
                    "knowledge_id": ch.knowledge_id,
                    "knowledge_base_id": ch.knowledge_base_id,
                    "chunk_index": ch.chunk_index,
                    "chunk_type": ch.chunk_type or "text",
                    "parent_chunk_id": ch.parent_chunk_id or "",
                    "score": 0.0,  # 官方图命中无检索分
                    "match_type": MATCH_TYPE_GRAPH,
                    "knowledge_title": getattr(kn, "title", "") or "",
                    "knowledge_filename": getattr(kn, "file_name", "") or "",
                    "knowledge_source": getattr(kn, "source", "") or "",
                    "knowledge_channel": getattr(kn, "channel", "") or "web",
                }
            )

        # 官方也会把 hits 里已有的（来自 search_entities_into_hits）合并；这里以 DB 校验为准
        chat.search_result = list(chat.search_result) + entity_hits
        from ragbase.chat_pipeline.merge import remove_duplicate_results

        chat.search_result = remove_duplicate_results(chat.search_result)
        if not chat.search_result:
            return ErrSearchNothing
        return next_fn()
