"""聊天管线图谱增强：从查询抽实体 + SearchNode 并入命中，对齐 extract_entity/search_entity。"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable

from ragbase.graph.config import neo4j_enabled, graph_store_available
from ragbase.graph.extract import ParseGraph
from ragbase.graph.prompts import EXTRACT_ENTITY_DESCRIPTION, OUTPUT_JSON_PROTOCOL
from ragbase.graph.repository import get_graph_repository
from ragbase.graph.types import GraphData, NameSpace

logger = logging.getLogger(__name__)

ChatFn = Callable[[list[dict[str, str]]], str]


def extract_entities_from_query(
    query: str,
    *,
    chat_fn: ChatFn | None,
) -> list[str]:
    """PluginExtractEntity：从用户问题里抽出实体名。"""
    if not graph_store_available() and not neo4j_enabled():
        return []
    q = (query or "").strip()
    if not q:
        return []
    if chat_fn is None:
        # 无模型时：按空白拆词，保底给 SearchNode 用
        return [t for t in re.split(r"\s+", q) if t][:8]
    messages = [
        {
            "role": "system",
            "content": EXTRACT_ENTITY_DESCRIPTION + "\n" + OUTPUT_JSON_PROTOCOL,
        },
        {"role": "user", "content": q},
    ]
    try:
        raw = chat_fn(messages)
        graph = ParseGraph(raw)
        names = [n.name for n in (graph.node or []) if n.name]
        if names:
            return names
    except Exception as exc:  # noqa: BLE001
        logger.warning("extract entities failed: %s", exc)
    return [q]


def search_entities_into_hits(
    *,
    knowledge_base_ids: list[str],
    entities: list[str],
    session=None,
    knowledge_ids: list[str] | None = None,
) -> dict[str, Any]:
    """PluginSearchEntity：对启用图谱的库 SearchNode，返回节点/关系与 chunk 证据。"""
    entities = [e for e in (entities or []) if e]
    if not entities or not knowledge_base_ids:
        return {"nodes": [], "relations": [], "chunk_ids": [], "graph": GraphData().to_dict()}

    repo = get_graph_repository()
    all_nodes = []
    all_relations = []
    chunk_ids: list[str] = []
    seen_chunks: set[str] = set()

    for kb_id in knowledge_base_ids:
        namespaces = [NameSpace(knowledge_base=kb_id)]
        if knowledge_ids:
            namespaces = [
                NameSpace(knowledge_base=kb_id, knowledge=kid) for kid in knowledge_ids
            ]
        for ns in namespaces:
            try:
                graph = repo.SearchNode(ns, entities)
            except Exception as exc:  # noqa: BLE001
                logger.warning("SearchNode failed: %s", exc)
                continue
            if graph is None:
                continue
            all_nodes.extend(graph.node or [])
            all_relations.extend(graph.relation or [])
            for n in graph.node or []:
                for cid in n.chunks or []:
                    if cid and cid not in seen_chunks:
                        seen_chunks.add(cid)
                        chunk_ids.append(cid)

    hits: list[dict[str, Any]] = []
    if session is not None and chunk_ids:
        from ragbase.store.db import RagbaseChunk

        rows = (
            session.query(RagbaseChunk)
            .filter(RagbaseChunk.id.in_(chunk_ids))
            .filter(RagbaseChunk.deleted_at.is_(None))
            .all()
        )
        by_id = {r.id: r for r in rows}
        for cid in chunk_ids:
            row = by_id.get(cid)
            if row is None:
                continue
            hits.append(
                {
                    "id": row.id,
                    "content": row.content or "",
                    "knowledge_id": row.knowledge_id,
                    "knowledge_base_id": row.knowledge_base_id,
                    "chunk_index": row.chunk_index,
                    "match_type": "graph",
                    "score": 1.0,
                }
            )

    return {
        "nodes": [
            {"id": n.id, "name": n.name, "knowledge_id": n.knowledge_id, "chunks": n.chunks}
            for n in all_nodes
        ],
        "relations": [
            {"node1": r.node1, "node2": r.node2, "type": r.type, "id": r.id}
            for r in all_relations
        ],
        "chunk_ids": chunk_ids,
        "hits": hits,
        "graph": json.loads(
            json.dumps(
                {
                    "node": [n.to_dict() for n in all_nodes],
                    "relation": [r.to_dict() for r in all_relations],
                },
                ensure_ascii=False,
            )
        ),
    }
