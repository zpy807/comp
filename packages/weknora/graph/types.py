"""图谱类型与公共查询上限，对齐 WeKnora types/extract_graph.go + graph_search.go。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


# SearchNode（Neo4j 内部检索）上限
GRAPH_SEARCH_MAX_SEED_NODES = 200
GRAPH_SEARCH_MAX_ROWS = 2000

# 公共 graph-search API 候选上限
GRAPH_SEARCH_MAX_SEEDS = 100
GRAPH_SEARCH_MAX_CANDIDATE_ROWS = 512
GRAPH_SEARCH_MAX_EVIDENCE = 512
GRAPH_SEARCH_MAX_NAME_RUNES = 512
GRAPH_SEARCH_MAX_ATTRIBUTE_RUNES = 1000
GRAPH_SEARCH_MAX_ATTRIBUTES = 20
GRAPH_SEARCH_MAX_CONTENT_RUNES = 2000
GRAPH_SEARCH_TIMEOUT_SEC = 10.0

NODE_PREFIX = "ENTITY"


@dataclass
class NameSpace:
    knowledge_base: str = ""
    knowledge: str = ""

    def labels(self) -> list[str]:
        out: list[str] = []
        if self.knowledge_base:
            out.append(self.knowledge_base)
        if self.knowledge:
            out.append(self.knowledge)
        return out


@dataclass
class GraphNode:
    name: str = ""
    chunks: list[str] = field(default_factory=list)
    attributes: list[str] = field(default_factory=list)
    id: str = ""
    knowledge_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"name": self.name}
        if self.chunks:
            d["chunks"] = list(self.chunks)
        if self.attributes:
            d["attributes"] = list(self.attributes)
        return d


@dataclass
class GraphRelation:
    node1: str = ""
    node2: str = ""
    type: str = ""
    id: str = ""
    source_id: str = ""
    target_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"node1": self.node1, "node2": self.node2, "type": self.type}


@dataclass
class GraphData:
    text: str = ""
    node: list[GraphNode] = field(default_factory=list)
    relation: list[GraphRelation] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {}
        if self.text:
            d["text"] = self.text
        if self.node:
            d["node"] = [n.to_dict() for n in self.node]
        if self.relation:
            d["relation"] = [r.to_dict() for r in self.relation]
        return d


@dataclass
class GraphSearchRequest:
    query: str = ""
    max_nodes: int = 0
    max_relations: int = 0
    max_source_chunks: int = 0

    def Normalize(self) -> None:
        self.query = (self.query or "").strip()
        if not self.query or len(self.query) > GRAPH_SEARCH_MAX_NAME_RUNES:
            raise ValueError(
                f"query must contain 1 to {GRAPH_SEARCH_MAX_NAME_RUNES} characters"
            )
        for name, attr, default, maximum in (
            ("max_nodes", "max_nodes", 50, 100),
            ("max_relations", "max_relations", 100, 200),
            ("max_source_chunks", "max_source_chunks", 20, 50),
        ):
            value = int(getattr(self, attr) or 0)
            if value < 0 or value > maximum:
                raise ValueError(
                    f"{name} must be between 1 and {maximum}, or 0 for the default"
                )
            if value == 0:
                value = default
            setattr(self, attr, value)


@dataclass
class GraphSearchCandidates:
    graph: GraphData | None = None
    truncation_reasons: list[str] = field(default_factory=list)


@dataclass
class GraphSearchEntity:
    id: str = ""
    name: str = ""
    knowledge_id: str = ""
    attributes: list[str] = field(default_factory=list)
    source_chunk_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "knowledge_id": self.knowledge_id,
            "attributes": list(self.attributes),
            "source_chunk_ids": list(self.source_chunk_ids),
        }


@dataclass
class GraphSearchRelation:
    id: str = ""
    source_id: str = ""
    target_id: str = ""
    type: str = ""
    source_chunk_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "source_id": self.source_id,
            "target_id": self.target_id,
            "type": self.type,
            "source_chunk_ids": list(self.source_chunk_ids),
        }


@dataclass
class GraphSearchSourceChunk:
    id: str = ""
    knowledge_id: str = ""
    title: str = ""
    content: str = ""
    chunk_index: int = 0
    start_at: int = 0
    end_at: int = 0
    content_truncated: bool = False
    title_truncated: bool = False
    tenant_id: int = 0
    knowledge_base_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "knowledge_id": self.knowledge_id,
            "title": self.title,
            "content": self.content,
            "chunk_index": self.chunk_index,
            "start_at": self.start_at,
            "end_at": self.end_at,
            "content_truncated": self.content_truncated,
            "title_truncated": self.title_truncated,
        }


@dataclass
class GraphSearchMeta:
    truncated: bool = False
    truncation_reasons: list[str] = field(default_factory=list)
    max_nodes: int = 0
    max_relations: int = 0
    max_source_chunks: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "truncated": self.truncated,
            "truncation_reasons": list(self.truncation_reasons),
            "max_nodes": self.max_nodes,
            "max_relations": self.max_relations,
            "max_source_chunks": self.max_source_chunks,
        }


@dataclass
class GraphSearchResult:
    knowledge_base_id: str = ""
    query: str = ""
    entities: list[GraphSearchEntity] = field(default_factory=list)
    relationships: list[GraphSearchRelation] = field(default_factory=list)
    source_chunks: list[GraphSearchSourceChunk] = field(default_factory=list)
    meta: GraphSearchMeta = field(default_factory=GraphSearchMeta)

    def to_dict(self) -> dict[str, Any]:
        return {
            "knowledge_base_id": self.knowledge_base_id,
            "query": self.query,
            "entities": [e.to_dict() for e in self.entities],
            "relationships": [r.to_dict() for r in self.relationships],
            "source_chunks": [c.to_dict() for c in self.source_chunks],
            "meta": self.meta.to_dict(),
        }


def remove_hyphen(s: str) -> str:
    return (s or "").replace("-", "_")


def entity_labels(namespace: NameSpace, *, prefix: str = NODE_PREFIX) -> list[str]:
    return [prefix + remove_hyphen(label) for label in namespace.labels()]
