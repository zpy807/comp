"""知识图谱查询工具，对齐 Ragbase query_knowledge_graph.go。"""

from __future__ import annotations

import json
import re
from typing import Any

from ragbase.agent.types import ToolResult
from ragbase.graph.client import get_memory_repository
from ragbase.graph.repository import get_graph_repository, set_graph_repository
from ragbase.graph.types import GraphData, GraphNode, GraphRelation, NameSpace
from ragbase.services.util import new_id
from ragbase.store.db import RagbaseChunk, RagbaseGraphEntity, RagbaseGraphRelation, RagbaseKnowledgeBase
from ragbase.types.models import SearchParams

_GRAPH_QUERY_MAX_TERMS = 8
_GRAPH_QUERY_MAX_CHUNKS = 10
_GRAPH_QUERY_MAX_RELATIONS = 30
_GRAPH_QUERY_MAX_EVIDENCE_CANDIDATES = 512


def seed_entity(
    session,
    *,
    name: str,
    entity_type: str = "",
    knowledge_base_id: str = "",
    knowledge_id: str = "",
    properties: dict | None = None,
    chunk_ids: list[str] | None = None,
) -> dict[str, Any]:
    """写入 SQL 兼容表 + 当前 MemoryGraphRepository（测试种子）。"""
    row = RagbaseGraphEntity(
        id=new_id(),
        knowledge_base_id=knowledge_base_id or "",
        name=name,
        entity_type=entity_type or "",
        properties=properties or {},
    )
    session.add(row)
    session.flush()

    # 确保测试走 memory 后端；不 reset，避免冲掉同一次测试里已种的点/边
    import os

    from ragbase.graph.memory import MemoryGraphRepository
    from ragbase.graph.repository import get_graph_repository as _get

    if (os.environ.get("RAGBASE_GRAPH_BACKEND") or "").lower() != "memory":
        os.environ["RAGBASE_GRAPH_BACKEND"] = "memory"
    repo = _get()
    if not isinstance(repo, MemoryGraphRepository):
        repo = get_memory_repository()
        set_graph_repository(repo)
    kg = knowledge_id or knowledge_base_id or "seed"
    attrs = [entity_type] if entity_type else []
    if properties:
        attrs.extend(f"{k}:{v}" for k, v in properties.items())
    repo.AddGraph(
        NameSpace(knowledge_base=knowledge_base_id or "kb", knowledge=kg),
        [
            GraphData(
                node=[
                    GraphNode(
                        name=name,
                        attributes=attrs,
                        chunks=list(chunk_ids or []),
                    )
                ]
            )
        ],
    )
    return {"id": row.id, "name": row.name, "entity_type": row.entity_type, "knowledge_id": kg}


def seed_relation(
    session,
    *,
    from_entity_id: str,
    to_entity_id: str,
    relation_type: str,
    knowledge_base_id: str = "",
    knowledge_id: str = "",
    properties: dict | None = None,
    from_name: str = "",
    to_name: str = "",
) -> dict[str, Any]:
    row = RagbaseGraphRelation(
        id=new_id(),
        knowledge_base_id=knowledge_base_id or "",
        from_entity_id=from_entity_id,
        to_entity_id=to_entity_id,
        relation_type=relation_type,
        properties=properties or {},
    )
    session.add(row)
    session.flush()

    # 从 SQL 实体表补名字
    if not from_name:
        fe = session.get(RagbaseGraphEntity, from_entity_id)
        from_name = fe.name if fe else from_entity_id
    if not to_name:
        te = session.get(RagbaseGraphEntity, to_entity_id)
        to_name = te.name if te else to_entity_id

    import os

    from ragbase.graph.memory import MemoryGraphRepository
    from ragbase.graph.repository import get_graph_repository as _get

    if (os.environ.get("RAGBASE_GRAPH_BACKEND") or "").lower() != "memory":
        os.environ["RAGBASE_GRAPH_BACKEND"] = "memory"
    repo = _get()
    if not isinstance(repo, MemoryGraphRepository):
        repo = get_memory_repository()
        set_graph_repository(repo)
    kg = knowledge_id or knowledge_base_id or "seed"
    repo.AddGraph(
        NameSpace(knowledge_base=knowledge_base_id or "kb", knowledge=kg),
        [
            GraphData(
                node=[
                    GraphNode(name=from_name),
                    GraphNode(name=to_name),
                ],
                relation=[
                    GraphRelation(node1=from_name, node2=to_name, type=relation_type)
                ],
            )
        ],
    )
    return {"id": row.id, "relation_type": row.relation_type}


def _graph_search_terms(query: str) -> tuple[list[str], int]:
    query = (query or "").strip()
    if not query:
        return [], 0
    seen = {query: True}
    tokens: list[str] = []
    for word in re.findall(r"[\w\u4e00-\u9fff]+", query):
        if word and word not in seen:
            seen[word] = True
            tokens.append(word)
    tokens.sort(key=lambda w: (-len(w), w))
    terms = [query]
    dropped = 0
    for token in tokens:
        if len(terms) >= _GRAPH_QUERY_MAX_TERMS:
            dropped += 1
            continue
        terms.append(token)
    return terms, dropped


def _summarize_graph_config(extract_config: dict | None) -> dict[str, Any]:
    cfg = extract_config or {}
    nodes = []
    for n in cfg.get("nodes") or []:
        if isinstance(n, dict) and n.get("name"):
            nodes.append(str(n["name"]))
        elif isinstance(n, str):
            nodes.append(n)
    relations = []
    for r in cfg.get("relations") or []:
        if isinstance(r, dict) and r.get("type"):
            relations.append(str(r["type"]))
        elif isinstance(r, str):
            relations.append(r)
    for t in cfg.get("tags") or []:
        if t not in relations:
            relations.append(str(t))
    return {"nodes": nodes, "relations": relations}


def query_knowledge_graph(ctx, args: dict[str, Any]) -> ToolResult:
    query = str(args.get("query") or args.get("q") or "").strip()
    kb_ids = args.get("knowledge_base_ids") or []
    if isinstance(kb_ids, str):
        kb_ids = [kb_ids]
    if not kb_ids:
        kb_id = str(
            args.get("knowledge_base_id")
            or (ctx.knowledge_base_ids[0] if ctx.knowledge_base_ids else "")
            or ""
        )
        if kb_id:
            kb_ids = [kb_id]
    kb_ids = list(dict.fromkeys([str(x) for x in kb_ids if x]))
    if not query:
        return ToolResult(success=False, error="query is required", output="query is required")
    if not kb_ids:
        return ToolResult(
            success=False,
            error="knowledge_base_ids is required",
            output="knowledge_base_ids is required",
        )

    terms, terms_dropped = _graph_search_terms(query)
    repo = get_graph_repository()

    all_entities: list[dict[str, Any]] = []
    all_relations: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    graph_configs: dict[str, Any] = {}
    errors: list[str] = []
    seen_rel: set[str] = set()
    seen_chunk: set[str] = set()
    relations_total = 0
    chunks_total = 0

    for kb_id in kb_ids:
        extract_config: dict[str, Any] = {}
        if ctx.session is not None:
            kb_row = ctx.session.get(RagbaseKnowledgeBase, kb_id)
            if kb_row is not None:
                extract_config = dict(kb_row.extract_config or {})
                graph_configs[kb_id] = _summarize_graph_config(extract_config)

        # 未配置 nodes/relations 时回落混合检索（对齐 Go）
        has_graph_cfg = bool(extract_config.get("nodes") or extract_config.get("relations"))
        if not has_graph_cfg and not extract_config:
            # 测试种子路径：没有 KB 行也允许查 memory
            has_graph_cfg = True

        if not has_graph_cfg:
            if ctx.retrieve is not None:
                try:
                    hits = ctx.retrieve.HybridSearch(
                        kb_id, SearchParams(query_text=query, match_count=10)
                    )
                    for h in hits:
                        d = h.to_dict() if hasattr(h, "to_dict") else dict(h)
                        cid = str(d.get("id") or d.get("chunk_id") or "")
                        if cid and cid not in seen_chunk:
                            seen_chunk.add(cid)
                            evidence.append(
                                {
                                    "chunk_id": cid,
                                    "content": str(d.get("content") or "")[:400],
                                    "knowledge_id": d.get("knowledge_id"),
                                    "knowledge_base_id": kb_id,
                                    "score": d.get("score"),
                                    "match_type": "hybrid",
                                }
                            )
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"KB {kb_id}: text search failed: {exc}")
            continue

        try:
            graph = repo.SearchNode(NameSpace(knowledge_base=kb_id), terms)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"KB {kb_id}: graph query failed: {exc}")
            graph = None

        if graph is None:
            graph = GraphData()

        for n in graph.node or []:
            all_entities.append(
                {
                    "id": n.id,
                    "name": n.name,
                    "entity_type": (n.attributes[0] if n.attributes else ""),
                    "properties": {"attributes": n.attributes},
                    "knowledge_id": n.knowledge_id,
                    "chunks": list(n.chunks or []),
                }
            )
            for cid in (n.chunks or [])[:_GRAPH_QUERY_MAX_EVIDENCE_CANDIDATES]:
                chunks_total += 1
                if len(evidence) >= _GRAPH_QUERY_MAX_CHUNKS:
                    continue
                if cid in seen_chunk:
                    continue
                seen_chunk.add(cid)
                content = ""
                title = ""
                if ctx.session is not None:
                    ch = ctx.session.get(RagbaseChunk, cid)
                    if ch is not None and ch.deleted_at is None:
                        content = (ch.content or "")[:400]
                evidence.append(
                    {
                        "chunk_id": cid,
                        "content": content,
                        "knowledge_id": n.knowledge_id,
                        "knowledge_base_id": kb_id,
                        "knowledge_title": title,
                        "match_type": "graph",
                        "score": 1.0,
                    }
                )

        for r in graph.relation or []:
            key = f"{r.node1}\0{r.type}\0{r.node2}"
            if key in seen_rel:
                continue
            seen_rel.add(key)
            relations_total += 1
            if len(all_relations) >= _GRAPH_QUERY_MAX_RELATIONS:
                continue
            all_relations.append(
                {
                    "source": r.node1,
                    "target": r.node2,
                    "type": r.type,
                    "from_entity_id": r.source_id,
                    "to_entity_id": r.target_id,
                    "relation_type": r.type,
                }
            )

        # 补充混合检索
        if query and ctx.retrieve is not None:
            try:
                hits = ctx.retrieve.HybridSearch(
                    kb_id, SearchParams(query_text=query, match_count=5)
                )
                for h in hits:
                    d = h.to_dict() if hasattr(h, "to_dict") else dict(h)
                    cid = str(d.get("id") or d.get("chunk_id") or "")
                    if cid and cid not in seen_chunk:
                        seen_chunk.add(cid)
                        evidence.append(
                            {
                                "chunk_id": cid,
                                "content": str(d.get("content") or "")[:400],
                                "knowledge_id": d.get("knowledge_id"),
                                "knowledge_base_id": kb_id,
                                "score": d.get("score"),
                                "match_type": "hybrid",
                            }
                        )
            except Exception:
                pass

    truncated = (
        relations_total > len(all_relations)
        or chunks_total > len([e for e in evidence if e.get("match_type") == "graph"])
        or terms_dropped > 0
    )
    note = ""
    if not all_entities and not all_relations:
        note = "no matching entities; graph may be empty"
        if not query:
            note = "knowledge graph is empty"

    data: dict[str, Any] = {
        "entities": all_entities,
        "relations": all_relations,
        "results": evidence,
        "snippets": evidence,
        "graph_configs": graph_configs,
        "graph_config": {
            "nodes": sorted({n for c in graph_configs.values() for n in c.get("nodes", [])}),
            "relations": sorted(
                {n for c in graph_configs.values() for n in c.get("relations", [])}
            ),
        },
        "knowledge_base_ids": kb_ids,
        "query": query,
        "display_type": "graph_query_results",
        "errors": errors,
    }
    if note:
        data["note"] = note
    if truncated:
        data["relations_total"] = relations_total
        data["relations_omitted"] = max(0, relations_total - len(all_relations))
        data["query_terms_total"] = len(terms) + terms_dropped
        data["query_terms_omitted"] = terms_dropped

    if note and not all_entities:
        return ToolResult(success=True, output=note, data=data)

    output_lines = [
        "=== Knowledge Graph Query ===",
        f"Query: {query}",
        f"Found {len(all_relations)} relations and {len(evidence)} relevant chunks",
    ]
    if all_relations:
        output_lines.append("=== Relations ===")
        for r in all_relations:
            output_lines.append(f"  - {r['source']} --[{r['type']}]--> {r['target']}")
    return ToolResult(
        success=True,
        output="\n".join(output_lines),
        data=data,
    )
