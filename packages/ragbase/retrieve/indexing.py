"""把分块写入/移出知识库绑定的检索引擎。"""

from __future__ import annotations

import logging
from typing import Any

from ragbase.retrieve.engines.base import IndexInfo
from ragbase.retrieve.factory import CreateRetrieveEngineForKB, TenantStoreOwnership
from ragbase.retrieve.registry import get_default_registry

logger = logging.getLogger(__name__)


def _engine_for_kb(session, kb) -> Any | None:
    if kb is None:
        return None
    registry = get_default_registry()
    registry.set_session(session)
    from ragbase.retrieve.bootstrap import build_engine_for_type
    from ragbase.retrieve.vector_store_svc import VectorStoreRepoAdapter

    registry.ConfigureRehydrate(
        repo=VectorStoreRepoAdapter(session),
        factory=lambda store: build_engine_for_type(
            getattr(store, "engine_type", "postgres"), session=session
        ),
    )
    try:
        return CreateRetrieveEngineForKB(
            registry,
            TenantStoreOwnership(session=session),
            int(getattr(kb, "tenant_id", None) or 1),
            (getattr(kb, "vector_store_id", None) or "").strip() or None,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("resolve retrieve engine for kb failed: %s", exc)
        return None


def chunks_to_index_infos(chunks: list[Any]) -> list[dict[str, Any]]:
    infos: list[dict[str, Any]] = []
    for ch in chunks:
        ctype = getattr(ch, "chunk_type", None) or "text"
        if ctype == "parent_text":
            continue
        emb = list(getattr(ch, "embedding", None) or [])
        if not emb:
            continue
        meta = dict(getattr(ch, "metadata_json", None) or {})
        infos.append(
            IndexInfo(
                id=ch.id,
                content=getattr(ch, "content", None) or "",
                embedding=emb,
                dimension=len(emb),
                knowledge_base_id=getattr(ch, "knowledge_base_id", None) or "",
                knowledge_id=getattr(ch, "knowledge_id", None) or "",
                chunk_id=ch.id,
                tag_id=meta.get("tag_id") or "",
                is_enabled=True
                if getattr(ch, "is_enabled", None) is None
                else bool(ch.is_enabled),
                source_id=ch.id,
                chunk_type=ctype,
                metadata=meta,
            )
        )
    return infos


def sync_index_for_knowledge(session, knowledge_id: str, kb=None) -> None:
    """按 knowledge 重写索引：先删后写当前未删除分块。"""
    from ragbase.store.db import RagbaseChunk, RagbaseKnowledge, RagbaseKnowledgeBase

    kn = session.get(RagbaseKnowledge, knowledge_id)
    if kn is None:
        return
    if kb is None:
        kb = session.get(RagbaseKnowledgeBase, kn.knowledge_base_id)
    engine = _engine_for_kb(session, kb)
    if engine is None:
        return
    engine.set_session(session)
    try:
        engine.DeleteByKnowledgeIDList([knowledge_id])
    except Exception as exc:  # noqa: BLE001
        logger.warning("DeleteByKnowledgeIDList failed: %s", exc)
    chunks = (
        session.query(RagbaseChunk)
        .filter_by(knowledge_id=knowledge_id)
        .filter(RagbaseChunk.deleted_at.is_(None))
        .all()
    )
    infos = chunks_to_index_infos(chunks)
    if not infos:
        return
    try:
        engine.BatchSave(infos)
    except Exception as exc:  # noqa: BLE001
        logger.warning("BatchSave index failed: %s", exc)


def delete_index_for_knowledge(session, knowledge_id: str, kb=None) -> None:
    from ragbase.store.db import RagbaseKnowledge, RagbaseKnowledgeBase

    kn = session.get(RagbaseKnowledge, knowledge_id)
    if kn is None and kb is None:
        return
    if kb is None and kn is not None:
        kb = session.get(RagbaseKnowledgeBase, kn.knowledge_base_id)
    engine = _engine_for_kb(session, kb)
    if engine is None:
        return
    engine.set_session(session)
    try:
        engine.DeleteByKnowledgeIDList([knowledge_id])
    except Exception as exc:  # noqa: BLE001
        logger.warning("delete index for knowledge failed: %s", exc)


def delete_index_for_chunks(session, chunk_ids: list[str], kb=None) -> None:
    if not chunk_ids or kb is None:
        return
    engine = _engine_for_kb(session, kb)
    if engine is None:
        return
    engine.set_session(session)
    try:
        engine.DeleteByChunkIDList(list(chunk_ids))
    except Exception as exc:  # noqa: BLE001
        logger.warning("delete index for chunks failed: %s", exc)
