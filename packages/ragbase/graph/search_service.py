"""公共 graph-search 服务，对齐 service/graph_search.go。"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any, Callable

from ragbase.graph.kb_flags import is_graph_enabled
from ragbase.graph.repository import get_graph_repository
from ragbase.graph.types import (
    GRAPH_SEARCH_MAX_ATTRIBUTE_RUNES,
    GRAPH_SEARCH_MAX_ATTRIBUTES,
    GRAPH_SEARCH_MAX_CONTENT_RUNES,
    GRAPH_SEARCH_MAX_EVIDENCE,
    GRAPH_SEARCH_MAX_NAME_RUNES,
    GraphSearchEntity,
    GraphSearchMeta,
    GraphSearchRelation,
    GraphSearchRequest,
    GraphSearchResult,
    GraphSearchSourceChunk,
    NameSpace,
)

logger = logging.getLogger(__name__)


class GraphSearchError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def graph_search_public_id(*parts: str) -> str:
    data = json.dumps(list(parts), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def default_evidence_loader(
    session,
    *,
    tenant_id: int,
    knowledge_base_id: str,
    chunk_ids: list[str],
) -> list[GraphSearchSourceChunk]:
    from ragbase.store.db import RagbaseChunk, RagbaseKnowledge

    if not chunk_ids:
        return []
    rows = (
        session.query(RagbaseChunk)
        .filter(RagbaseChunk.id.in_(chunk_ids))
        .filter(RagbaseChunk.deleted_at.is_(None))
        .filter(RagbaseChunk.is_enabled.is_(True))
        .filter_by(knowledge_base_id=knowledge_base_id, tenant_id=tenant_id)
        .all()
    )
    kn_ids = {r.knowledge_id for r in rows}
    titles = {}
    if kn_ids:
        for kn in (
            session.query(RagbaseKnowledge)
            .filter(RagbaseKnowledge.id.in_(list(kn_ids)))
            .all()
        ):
            titles[kn.id] = kn.title or kn.file_name or ""
    out: list[GraphSearchSourceChunk] = []
    for r in rows:
        title = titles.get(r.knowledge_id, "")
        content = r.content or ""
        title_trunc = False
        content_trunc = False
        if len(title) > GRAPH_SEARCH_MAX_NAME_RUNES:
            title = title[:GRAPH_SEARCH_MAX_NAME_RUNES]
            title_trunc = True
        if len(content) > GRAPH_SEARCH_MAX_CONTENT_RUNES:
            content = content[:GRAPH_SEARCH_MAX_CONTENT_RUNES]
            content_trunc = True
        out.append(
            GraphSearchSourceChunk(
                id=r.id,
                knowledge_id=r.knowledge_id,
                title=title,
                content=content,
                chunk_index=int(r.chunk_index or 0),
                start_at=int(r.start_at or 0),
                end_at=int(r.end_at or 0),
                content_truncated=content_trunc,
                title_truncated=title_trunc,
                tenant_id=int(r.tenant_id or 0),
                knowledge_base_id=r.knowledge_base_id,
            )
        )
    return out


class GraphSearchService:
    def __init__(
        self,
        *,
        graph_repo=None,
        evidence_fn: Callable[..., list[GraphSearchSourceChunk]] | None = None,
        session=None,
    ):
        self.graph = graph_repo if graph_repo is not None else get_graph_repository()
        self.evidence_fn = evidence_fn or default_evidence_loader
        self.session = session

    def Search(self, kb: Any, req: GraphSearchRequest) -> GraphSearchResult:
        if kb is None:
            raise GraphSearchError(403, "An explicit read grant for this knowledge base is required")
        try:
            req.Normalize()
        except ValueError as exc:
            raise GraphSearchError(400, str(exc)) from exc
        if not is_graph_enabled(kb):
            raise GraphSearchError(409, "Knowledge graph is not enabled for this knowledge base")

        kb_id = kb.get("id") if isinstance(kb, dict) else getattr(kb, "id", "")
        tenant_id = (
            kb.get("tenant_id") if isinstance(kb, dict) else getattr(kb, "tenant_id", 1)
        ) or 1

        try:
            candidates = self.graph.SearchGraph(
                NameSpace(knowledge_base=str(kb_id)), req.query
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("graph search failed")
            raise GraphSearchError(
                503, "Knowledge graph query is temporarily unavailable"
            ) from exc

        if candidates is None or candidates.graph is None:
            raise GraphSearchError(503, "Knowledge graph backend is not configured")

        result = GraphSearchResult(
            knowledge_base_id=str(kb_id),
            query=req.query,
            entities=[],
            relationships=[],
            source_chunks=[],
            meta=GraphSearchMeta(
                truncation_reasons=[],
                max_nodes=req.max_nodes,
                max_relations=req.max_relations,
                max_source_chunks=req.max_source_chunks,
            ),
        )

        def mark(reason: str) -> None:
            result.meta.truncated = True
            if reason not in result.meta.truncation_reasons:
                result.meta.truncation_reasons.append(reason)

        for reason in candidates.truncation_reasons or []:
            mark(reason)

        ids: list[str] = []
        wanted: dict[str, bool] = {}
        eligible: dict[str, list[str]] = {}
        for node in candidates.graph.node or []:
            if (
                node is None
                or not node.id
                or not node.name
                or not node.knowledge_id
                or not node.chunks
            ):
                continue
            if (
                len(node.name) > GRAPH_SEARCH_MAX_NAME_RUNES
                or len(node.knowledge_id) > 128
                or len(node.chunks) > GRAPH_SEARCH_MAX_EVIDENCE
            ):
                mark("entity_fields")
                continue
            chunk_ids: list[str] = []
            additional: list[str] = []
            valid = True
            for cid in node.chunks:
                if not cid or len(cid) > 128:
                    valid = False
                    mark("entity_fields")
                    break
                if cid not in chunk_ids:
                    chunk_ids.append(cid)
                    if not wanted.get(cid):
                        additional.append(cid)
            if not valid:
                continue
            if len(ids) + len(additional) > GRAPH_SEARCH_MAX_EVIDENCE:
                mark("candidate_source_chunks")
                continue
            for cid in additional:
                wanted[cid] = True
                ids.append(cid)
            eligible[node.id] = sorted(chunk_ids)

        sources: dict[str, GraphSearchSourceChunk] = {}
        if ids and self.session is not None:
            try:
                rows = self.evidence_fn(
                    self.session,
                    tenant_id=int(tenant_id),
                    knowledge_base_id=str(kb_id),
                    chunk_ids=ids,
                )
            except Exception as exc:  # noqa: BLE001
                logger.exception("evidence load failed")
                raise GraphSearchError(
                    500, "Failed to validate graph source chunks"
                ) from exc
            for row in rows:
                if wanted.get(row.id) and row.tenant_id == int(tenant_id) and row.knowledge_base_id == str(kb_id):
                    sources[row.id] = row

        nodes: dict[str, GraphSearchEntity] = {}
        public_ids: dict[str, bool] = {}
        returned_sources: dict[str, bool] = {}
        for node in candidates.graph.node or []:
            if node is None:
                continue
            chunk_ids = eligible.get(node.id)
            if chunk_ids is None:
                continue
            valid = True
            extra = 0
            for cid in chunk_ids:
                row = sources.get(cid)
                if row is None or row.knowledge_id != node.knowledge_id:
                    valid = False
                    break
                if not returned_sources.get(cid):
                    extra += 1
            if not valid:
                continue
            pid = graph_search_public_id("entity", str(kb_id), node.knowledge_id, node.name)
            if public_ids.get(pid):
                continue
            if len(result.entities) >= req.max_nodes:
                mark("max_nodes")
                continue
            if len(result.source_chunks) + extra > req.max_source_chunks:
                mark("max_source_chunks")
                continue
            attributes: list[str] = []
            for i, attribute in enumerate(node.attributes or []):
                if i == GRAPH_SEARCH_MAX_ATTRIBUTES:
                    mark("entity_fields")
                    break
                text = attribute
                if len(text) > GRAPH_SEARCH_MAX_ATTRIBUTE_RUNES:
                    text = text[:GRAPH_SEARCH_MAX_ATTRIBUTE_RUNES]
                    mark("entity_fields")
                attributes.append(text)
            entity = GraphSearchEntity(
                id=pid,
                name=node.name,
                knowledge_id=node.knowledge_id,
                attributes=attributes,
                source_chunk_ids=list(chunk_ids),
            )
            nodes[node.id] = entity
            public_ids[pid] = True
            result.entities.append(entity)
            for cid in chunk_ids:
                if returned_sources.get(cid):
                    continue
                row = sources[cid]
                result.source_chunks.append(row)
                returned_sources[cid] = True
                if row.content_truncated or row.title_truncated:
                    mark("source_fields")

        seen_relations: dict[str, bool] = {}
        for relation in candidates.graph.relation or []:
            if relation is None:
                continue
            source = nodes.get(relation.source_id)
            target = nodes.get(relation.target_id)
            if (
                source is None
                or target is None
                or source.knowledge_id != target.knowledge_id
                or not relation.type
            ):
                continue
            if len(relation.type) > 128:
                mark("relation_fields")
                continue
            rid = graph_search_public_id("relation", source.id, target.id, relation.type)
            if seen_relations.get(rid):
                continue
            seen_relations[rid] = True
            if len(result.relationships) >= req.max_relations:
                mark("max_relations")
                continue
            chunk_ids = list(source.source_chunk_ids)
            for cid in target.source_chunk_ids:
                if cid not in chunk_ids:
                    chunk_ids.append(cid)
            chunk_ids.sort()
            result.relationships.append(
                GraphSearchRelation(
                    id=rid,
                    source_id=source.id,
                    target_id=target.id,
                    type=relation.type,
                    source_chunk_ids=chunk_ids,
                )
            )
        return result
