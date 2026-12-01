"""内存图谱仓库：行为对齐 Neo4j SearchNode / SearchGraph / AddGraph / DelGraph。"""

from __future__ import annotations

import itertools
import threading
from dataclasses import dataclass, field

from weknora.graph.types import (
    GRAPH_SEARCH_MAX_CANDIDATE_ROWS,
    GRAPH_SEARCH_MAX_ROWS,
    GRAPH_SEARCH_MAX_SEED_NODES,
    GRAPH_SEARCH_MAX_SEEDS,
    GraphData,
    GraphNode,
    GraphRelation,
    GraphSearchCandidates,
    NameSpace,
    entity_labels,
)


def _union_unique(a: list[str], b: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for x in list(a or []) + list(b or []):
        if x is None:
            continue
        s = str(x)
        if s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


@dataclass
class _MemNode:
    element_id: str
    name: str
    kg: str
    labels: set[str] = field(default_factory=set)
    attributes: list[str] = field(default_factory=list)
    chunks: list[str] = field(default_factory=list)


@dataclass
class _MemRel:
    element_id: str
    source_id: str
    target_id: str
    type: str
    kg: str


class MemoryGraphRepository:
    """测试友好的内存实现；可 reset。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._id_seq = itertools.count(1)
        self._nodes: dict[str, _MemNode] = {}
        # (name, kg) → element_id
        self._by_key: dict[tuple[str, str], str] = {}
        self._rels: dict[str, _MemRel] = {}
        # (src, tgt, type, kg) → element_id
        self._rel_key: dict[tuple[str, str, str, str], str] = {}

    def reset(self) -> None:
        with self._lock:
            self._nodes.clear()
            self._by_key.clear()
            self._rels.clear()
            self._rel_key.clear()
            self._id_seq = itertools.count(1)

    def _next_id(self, prefix: str) -> str:
        return f"{prefix}{next(self._id_seq)}"

    def AddGraph(self, namespace: NameSpace, graphs: list[GraphData]) -> None:
        labels = set(entity_labels(namespace))
        kg = namespace.knowledge or ""
        with self._lock:
            for graph in graphs or []:
                if graph is None:
                    continue
                for node in sorted(graph.node or [], key=lambda n: (n.name or "")):
                    if node is None or not node.name:
                        continue
                    key = (node.name, kg)
                    eid = self._by_key.get(key)
                    if eid is None:
                        eid = self._next_id("n")
                        self._by_key[key] = eid
                        self._nodes[eid] = _MemNode(
                            element_id=eid,
                            name=node.name,
                            kg=kg,
                            labels=set(labels),
                            attributes=list(node.attributes or []),
                            chunks=list(node.chunks or []),
                        )
                    else:
                        mem = self._nodes[eid]
                        mem.labels |= labels
                        mem.attributes = _union_unique(mem.attributes, node.attributes or [])
                        mem.chunks = _union_unique(mem.chunks, node.chunks or [])
                for rel in graph.relation or []:
                    if rel is None or not rel.node1 or not rel.node2 or not rel.type:
                        continue
                    src_key = (rel.node1, kg)
                    tgt_key = (rel.node2, kg)
                    if src_key not in self._by_key:
                        sid = self._next_id("n")
                        self._by_key[src_key] = sid
                        self._nodes[sid] = _MemNode(
                            element_id=sid, name=rel.node1, kg=kg, labels=set(labels)
                        )
                    if tgt_key not in self._by_key:
                        tid = self._next_id("n")
                        self._by_key[tgt_key] = tid
                        self._nodes[tid] = _MemNode(
                            element_id=tid, name=rel.node2, kg=kg, labels=set(labels)
                        )
                    sid = self._by_key[src_key]
                    tid = self._by_key[tgt_key]
                    rkey = (sid, tid, rel.type, kg)
                    if rkey in self._rel_key:
                        continue
                    rid = self._next_id("r")
                    self._rel_key[rkey] = rid
                    self._rels[rid] = _MemRel(
                        element_id=rid,
                        source_id=sid,
                        target_id=tid,
                        type=rel.type,
                        kg=kg,
                    )

    def DelGraph(self, namespaces: list[NameSpace]) -> None:
        with self._lock:
            for ns in namespaces or []:
                labels = set(entity_labels(ns))
                kg = ns.knowledge or ""
                drop_ids = [
                    eid
                    for eid, n in self._nodes.items()
                    if n.kg == kg and (n.labels & labels)
                ]
                drop_set = set(drop_ids)
                for rid, rel in list(self._rels.items()):
                    if rel.source_id in drop_set or rel.target_id in drop_set:
                        key = (
                            rel.source_id,
                            rel.target_id,
                            rel.type,
                            rel.kg,
                        )
                        self._rel_key.pop(key, None)
                        self._rels.pop(rid, None)
                for eid in drop_ids:
                    n = self._nodes.pop(eid, None)
                    if n is not None:
                        self._by_key.pop((n.name, n.kg), None)

    def _has_relation(self, eid: str) -> bool:
        for rel in self._rels.values():
            if rel.source_id == eid or rel.target_id == eid:
                return True
        return False

    def _label_match(self, node: _MemNode, namespace: NameSpace) -> bool:
        want = set(entity_labels(namespace))
        if not want:
            return False
        # KB-only 查询：只要带有 KB 标签即可（跨文档）
        if namespace.knowledge:
            return want.issubset(node.labels) and (
                not namespace.knowledge or node.kg == namespace.knowledge
            )
        # 仅 KB：节点标签含 ENTITY{kb}
        return bool(want & node.labels)

    def SearchNode(self, namespace: NameSpace, nodes: list[str]) -> GraphData | None:
        terms = [t for t in (nodes or []) if t]
        if not terms:
            return GraphData()
        with self._lock:
            candidates: list[_MemNode] = []
            for n in self._nodes.values():
                if not self._label_match(n, namespace):
                    continue
                if not any(t in n.name for t in terms):
                    continue
                if not self._has_relation(n.element_id):
                    continue
                candidates.append(n)

            def seed_key(n: _MemNode) -> tuple:
                exact = 0 if n.name in terms else 1
                return (exact, len(n.name), n.name, n.kg, n.element_id)

            candidates.sort(key=seed_key)
            seeds = candidates[:GRAPH_SEARCH_MAX_SEED_NODES]
            seed_ids = [s.element_id for s in seeds]
            seed_index = {eid: i for i, eid in enumerate(seed_ids)}

            rows: list[tuple[int, str, _MemRel, str]] = []
            for rel in self._rels.values():
                src_i = seed_index.get(rel.source_id)
                tgt_i = seed_index.get(rel.target_id)
                if src_i is None and tgt_i is None:
                    continue
                # 只从更早种子展开；另一端若也是种子且更晚则跳过反向重复
                if src_i is not None and (tgt_i is None or src_i <= tgt_i):
                    earlier = seed_ids[:src_i]
                    if rel.target_id in earlier:
                        continue
                    rows.append((src_i, rel.element_id, rel, rel.source_id))
                elif tgt_i is not None:
                    earlier = seed_ids[:tgt_i]
                    if rel.source_id in earlier:
                        continue
                    rows.append((tgt_i, rel.element_id, rel, rel.target_id))

            rows.sort(key=lambda x: (x[0], x[1]))
            rows = rows[:GRAPH_SEARCH_MAX_ROWS]

            node_seen: dict[str, GraphNode] = {}
            out_nodes: list[GraphNode] = []
            out_rels: list[GraphRelation] = []
            rel_seen: set[str] = set()

            def ensure(eid: str) -> GraphNode:
                if eid in node_seen:
                    return node_seen[eid]
                mem = self._nodes[eid]
                gn = GraphNode(
                    name=mem.name,
                    chunks=list(mem.chunks),
                    attributes=list(mem.attributes),
                    id=mem.element_id,
                    knowledge_id=mem.kg,
                )
                node_seen[eid] = gn
                out_nodes.append(gn)
                return gn

            for _si, _rid, rel, seed_eid in rows:
                ensure(seed_eid)
                other = rel.target_id if seed_eid == rel.source_id else rel.source_id
                ensure(other)
                if rel.element_id in rel_seen:
                    continue
                rel_seen.add(rel.element_id)
                src = ensure(rel.source_id)
                tgt = ensure(rel.target_id)
                out_rels.append(
                    GraphRelation(
                        node1=src.name,
                        node2=tgt.name,
                        type=rel.type,
                        id=rel.element_id,
                        source_id=rel.source_id,
                        target_id=rel.target_id,
                    )
                )
            return GraphData(node=out_nodes, relation=out_rels)

    def SearchGraph(self, namespace: NameSpace, query: str) -> GraphSearchCandidates | None:
        """公共查询：保留无关系实体（isolate），带截断标记。"""
        q = (query or "").strip()
        out = GraphSearchCandidates(graph=GraphData(), truncation_reasons=[])
        if not q:
            return out
        # 公共 API 只接受整库命名空间
        if not namespace.knowledge_base or namespace.knowledge:
            raise ValueError("graph search requires exactly one knowledge base")
        with self._lock:
            seeds_all: list[_MemNode] = []
            for n in self._nodes.values():
                if not self._label_match(n, namespace):
                    continue
                if q not in n.name:
                    continue
                seeds_all.append(n)

            def seed_key(n: _MemNode) -> tuple:
                exact = 0 if n.name == q else 1
                return (exact, len(n.name), n.name, n.kg, n.element_id)

            seeds_all.sort(key=seed_key)
            if len(seeds_all) > GRAPH_SEARCH_MAX_SEEDS:
                out.truncation_reasons.append("candidate_seeds")
            seeds = seeds_all[:GRAPH_SEARCH_MAX_SEEDS]
            seen: dict[str, GraphNode] = {}
            for s in seeds:
                gn = GraphNode(
                    name=s.name,
                    chunks=list(s.chunks),
                    attributes=list(s.attributes),
                    id=s.element_id,
                    knowledge_id=s.kg,
                )
                seen[s.element_id] = gn
                out.graph.node.append(gn)
            if not seeds:
                return out

            seed_ids = [s.element_id for s in seeds]
            seed_index = {eid: i for i, eid in enumerate(seed_ids)}
            rows: list[tuple[int, str, _MemRel]] = []
            for rel in self._rels.values():
                src_i = seed_index.get(rel.source_id)
                tgt_i = seed_index.get(rel.target_id)
                if src_i is None and tgt_i is None:
                    continue
                if src_i is not None and (tgt_i is None or src_i <= tgt_i):
                    if rel.target_id in seed_ids[:src_i]:
                        continue
                    rows.append((src_i, rel.element_id, rel))
                elif tgt_i is not None:
                    if rel.source_id in seed_ids[:tgt_i]:
                        continue
                    rows.append((tgt_i, rel.element_id, rel))
            rows.sort(key=lambda x: (x[0], x[1]))
            if len(rows) > GRAPH_SEARCH_MAX_CANDIDATE_ROWS:
                out.truncation_reasons.append("candidate_relations")
            for _si, _rid, rel in rows[:GRAPH_SEARCH_MAX_CANDIDATE_ROWS]:
                for eid in (rel.source_id, rel.target_id):
                    if eid in seen:
                        continue
                    mem = self._nodes.get(eid)
                    if mem is None:
                        continue
                    gn = GraphNode(
                        name=mem.name,
                        chunks=list(mem.chunks),
                        attributes=list(mem.attributes),
                        id=mem.element_id,
                        knowledge_id=mem.kg,
                    )
                    seen[eid] = gn
                    out.graph.node.append(gn)
                out.graph.relation.append(
                    GraphRelation(
                        id=rel.element_id,
                        source_id=rel.source_id,
                        target_id=rel.target_id,
                        type=rel.type,
                        node1=seen[rel.source_id].name if rel.source_id in seen else "",
                        node2=seen[rel.target_id].name if rel.target_id in seen else "",
                    )
                )
            return out
