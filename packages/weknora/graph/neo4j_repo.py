"""Neo4j 图谱仓库，Cypher 对齐 WeKnora neo4j/repository.go + graph_search.go。"""

from __future__ import annotations

import logging
from typing import Any

from weknora.graph.types import (
    GRAPH_SEARCH_MAX_ROWS,
    GRAPH_SEARCH_MAX_SEED_NODES,
    GRAPH_SEARCH_MAX_SEEDS,
    GRAPH_SEARCH_TIMEOUT_SEC,
    GraphData,
    GraphNode,
    GraphRelation,
    GraphSearchCandidates,
    NameSpace,
    entity_labels,
)

logger = logging.getLogger(__name__)


class ConfigError(RuntimeError):
    """Neo4j SDK 缺失或配置不可用。"""


def _require_neo4j():
    try:
        import neo4j  # noqa: F401
        from neo4j import GraphDatabase  # noqa: F401
    except ImportError as exc:
        raise ConfigError(
            "neo4j package is not installed; pip install neo4j or use WEKNORA_GRAPH_BACKEND=memory"
        ) from exc
    return __import__("neo4j")


def _canonical_endpoints(source: str, target: str) -> tuple[str, str]:
    if source <= target:
        return source, target
    return target, source


class Neo4jGraphRepository:
    def __init__(self, driver: Any, *, node_prefix: str = "ENTITY"):
        if driver is None:
            raise ConfigError("neo4j driver is None")
        self.driver = driver
        self.node_prefix = node_prefix

    def Labels(self, namespace: NameSpace) -> list[str]:
        return entity_labels(namespace, prefix=self.node_prefix)

    def Label(self, namespace: NameSpace) -> str:
        return ":".join(self.Labels(namespace))

    def AddGraph(self, namespace: NameSpace, graphs: list[GraphData]) -> None:
        if self.driver is None:
            logger.warning("NOT SUPPORT RETRIEVE GRAPH")
            return
        for graph in graphs or []:
            self._add_one(namespace, graph)

    def _add_one(self, namespace: NameSpace, graph: GraphData) -> None:
        labels = self.Labels(namespace)
        node_import_query = """
            UNWIND $data AS row
            WITH row ORDER BY row.name ASC, row.knowledge_id ASC
            CALL apoc.merge.node(row.labels, {name: row.name, kg: row.knowledge_id}, row.props, {}) YIELD node
            SET node.chunks = apoc.coll.union(node.chunks, row.chunks)
            RETURN distinct 'done' AS result
        """
        rel_import_query = """
            UNWIND $data AS row
            WITH row,
                 CASE WHEN row.source <= row.target THEN row.source ELSE row.target END AS first_name,
                 CASE WHEN row.source <= row.target THEN row.source_labels ELSE row.target_labels END AS first_labels,
                 CASE WHEN row.source <= row.target THEN row.target ELSE row.source END AS second_name,
                 CASE WHEN row.source <= row.target THEN row.target_labels ELSE row.source_labels END AS second_labels
            ORDER BY first_name ASC, second_name ASC, row.type ASC
            CALL apoc.merge.node(
                first_labels, {name: first_name, kg: row.knowledge_id}, {}, {}
            ) YIELD node AS first_node
            CALL apoc.merge.node(
                second_labels, {name: second_name, kg: row.knowledge_id}, {}, {}
            ) YIELD node AS second_node
            WITH row, first_name, first_node, second_node,
                 CASE WHEN row.source = first_name THEN first_node ELSE second_node END AS source,
                 CASE WHEN row.target = first_name THEN first_node ELSE second_node END AS target
            CALL apoc.merge.relationship(source, row.type, {}, row.attributes, target) YIELD rel
            RETURN distinct 'done'
        """
        node_data: list[dict[str, Any]] = []
        for node in graph.node or []:
            if node is None or not node.name:
                continue
            node_data.append(
                {
                    "name": node.name,
                    "knowledge_id": namespace.knowledge,
                    "props": {"attributes": list(node.attributes or [])},
                    "chunks": list(node.chunks or []),
                    "labels": labels,
                }
            )
        node_data.sort(key=lambda r: r["name"])

        rel_data: list[dict[str, Any]] = []
        for rel in graph.relation or []:
            if rel is None:
                continue
            rel_data.append(
                {
                    "source": rel.node1,
                    "target": rel.node2,
                    "knowledge_id": namespace.knowledge,
                    "type": rel.type,
                    "source_labels": labels,
                    "target_labels": labels,
                    "attributes": {},
                }
            )
        rel_data.sort(
            key=lambda r: (
                *_canonical_endpoints(r["source"], r["target"]),
                r["type"],
                r["source"],
                r["target"],
            )
        )

        def _work(tx):
            if node_data:
                tx.run(node_import_query, data=node_data).consume()
            if rel_data:
                tx.run(rel_import_query, data=rel_data).consume()

        with self.driver.session() as session:
            session.execute_write(_work)

    def DelGraph(self, namespaces: list[NameSpace]) -> None:
        if self.driver is None:
            logger.warning("NOT SUPPORT RETRIEVE GRAPH")
            return

        def _work(tx):
            for namespace in namespaces or []:
                label_expr = self.Label(namespace)
                params = {"knowledge_id": namespace.knowledge}
                delete_rels = f"""
                    CALL apoc.periodic.iterate(
                        "MATCH (n:{label_expr} {{kg: $knowledge_id}})-[r]-(m:{label_expr} {{kg: $knowledge_id}}) RETURN r",
                        "DELETE r",
                        {{batchSize: 1000, parallel: true, params: {{knowledge_id: $knowledge_id}}}}
                    ) YIELD failedBatches, failedOperations, wasTerminated
                    RETURN failedBatches, failedOperations, wasTerminated
                """
                delete_nodes = f"""
                    CALL apoc.periodic.iterate(
                        "MATCH (n:{label_expr} {{kg: $knowledge_id}}) RETURN n",
                        "DELETE n",
                        {{batchSize: 1000, parallel: true, params: {{knowledge_id: $knowledge_id}}}}
                    ) YIELD failedBatches, failedOperations, wasTerminated
                    RETURN failedBatches, failedOperations, wasTerminated
                """
                for q in (delete_rels, delete_nodes):
                    rec = tx.run(q, **params).single()
                    if rec is None:
                        continue
                    if (
                        rec["failedBatches"]
                        or rec["failedOperations"]
                        or rec["wasTerminated"]
                    ):
                        raise RuntimeError(
                            f"incomplete APOC deletion: {dict(rec)}"
                        )

        with self.driver.session() as session:
            session.execute_write(_work)

    def SearchNode(self, namespace: NameSpace, nodes: list[str]) -> GraphData | None:
        if self.driver is None:
            logger.warning("NOT SUPPORT RETRIEVE GRAPH")
            return None
        label_expr = self.Label(namespace)
        query = f"""
            MATCH (n:{label_expr})
            WHERE ANY(nodeText IN $nodes WHERE n.name CONTAINS nodeText)
              AND EXISTS {{ (n)--() }}
            WITH n,
                 CASE WHEN n.name IN $nodes THEN 0 ELSE 1 END AS seed_rank,
                 size(n.name) AS name_len,
                 n.name AS name
            ORDER BY seed_rank, name_len, name, n.kg, elementId(n)
            LIMIT $maxSeedNodes
            WITH collect(n) AS seeds
            UNWIND range(0, size(seeds) - 1) AS seed_index
            WITH seeds[seed_index] AS n, seeds[0..seed_index] AS earlier_seeds, seed_index
            MATCH (n)-[r]-(m:{label_expr})
            WHERE NOT m IN earlier_seeds
            WITH n, r, m, seed_index
            ORDER BY seed_index, elementId(r)
            LIMIT $maxRows
            RETURN n, r, m
        """
        params = {
            "nodes": list(nodes or []),
            "maxSeedNodes": GRAPH_SEARCH_MAX_SEED_NODES,
            "maxRows": GRAPH_SEARCH_MAX_ROWS,
        }

        def _work(tx):
            result = tx.run(query, **params)
            return self._decode_search_node(result)

        with self.driver.session() as session:
            return session.execute_read(_work)

    def _decode_search_node(self, result) -> GraphData:
        graph = GraphData()
        node_seen: dict[str, GraphNode] = {}
        relation_seen: set[str] = set()
        for record in result:
            n = record["n"]
            m = record["m"]
            r = record["r"]
            for node in (n, m):
                eid = node.element_id
                if eid in node_seen:
                    continue
                decoded = self._decode_node(node)
                node_seen[eid] = decoded
                graph.node.append(decoded)
            start_id = r.start_node.element_id if hasattr(r, "start_node") else r.nodes[0].element_id
            end_id = r.end_node.element_id if hasattr(r, "end_node") else r.nodes[1].element_id
            # neo4j driver Relationship: start_node / end_node
            try:
                start_id = r.start_node.element_id
                end_id = r.end_node.element_id
            except Exception:
                pass
            source_id, target_id = start_id, end_id
            if r.element_id in relation_seen:
                continue
            relation_seen.add(r.element_id)
            graph.relation.append(
                GraphRelation(
                    node1=node_seen[source_id].name,
                    node2=node_seen[target_id].name,
                    type=r.type,
                    id=r.element_id,
                    source_id=source_id,
                    target_id=target_id,
                )
            )
        return graph

    def _decode_node(self, node) -> GraphNode:
        props = dict(node)
        chunks = props.get("chunks") or []
        attrs = props.get("attributes") or []
        return GraphNode(
            name=str(props.get("name") or ""),
            chunks=[str(c) for c in chunks],
            attributes=[str(a) for a in attrs],
            id=node.element_id,
            knowledge_id=str(props.get("kg") or ""),
        )

    def _graph_search_label(self, namespace: NameSpace) -> str:
        if not namespace.knowledge_base or namespace.knowledge:
            raise ValueError("graph search requires exactly one knowledge base")
        labels = self.Labels(namespace)
        quoted = ["`" + label.replace("`", "``") + "`" for label in labels]
        return ":".join(quoted)

    def SearchGraph(self, namespace: NameSpace, query: str) -> GraphSearchCandidates | None:
        if self.driver is None:
            return None
        label = self._graph_search_label(namespace)
        proj = (
            lambda alias: f"""{alias} {{
                id: elementId({alias}),
                name: substring({alias}.name, 0, 513),
                knowledge_id: substring({alias}.kg, 0, 129),
                chunks: [c IN {alias}.chunks[..513] | substring(c, 0, 129)],
                attributes: [a IN {alias}.attributes[..21] | substring(a, 0, 1001)]
            }}"""
        )

        def _work(tx):
            out = GraphSearchCandidates(graph=GraphData(), truncation_reasons=[])
            seed_result = tx.run(
                f"""
                MATCH (n:{label})
                WHERE n.name CONTAINS $query
                WITH n ORDER BY CASE WHEN n.name = $query THEN 0 ELSE 1 END,
                    size(n.name), n.name, n.kg, elementId(n)
                LIMIT $probeLimit
                RETURN {proj("n")} AS n
                """,
                query=query,
                probeLimit=GRAPH_SEARCH_MAX_SEEDS + 1,
            )
            seed_ids: list[str] = []
            seen: set[str] = set()
            for record in seed_result:
                if len(seed_ids) == GRAPH_SEARCH_MAX_SEEDS:
                    out.truncation_reasons.append("candidate_seeds")
                    continue
                node = self._decode_projection(record["n"])
                seed_ids.append(node.id)
                seen.add(node.id)
                out.graph.node.append(node)
            if not seed_ids:
                return out
            from weknora.graph.types import GRAPH_SEARCH_MAX_CANDIDATE_ROWS

            rows = tx.run(
                f"""
                UNWIND range(0, size($seeds) - 1) AS seed_index
                MATCH (n:{label}) WHERE elementId(n) = $seeds[seed_index]
                MATCH (n)-[r]-(m:{label})
                WHERE NOT elementId(m) IN $seeds[0..seed_index]
                WITH n, r, m, seed_index ORDER BY seed_index, elementId(r)
                LIMIT $probeLimit
                RETURN {proj("n")} AS n, {proj("m")} AS m,
                    elementId(r) AS id, elementId(startNode(r)) AS source_id,
                    elementId(endNode(r)) AS target_id, substring(type(r), 0, 129) AS type
                """,
                seeds=seed_ids,
                probeLimit=GRAPH_SEARCH_MAX_CANDIDATE_ROWS + 1,
            )
            count = 0
            for record in rows:
                if count == GRAPH_SEARCH_MAX_CANDIDATE_ROWS:
                    out.truncation_reasons.append("candidate_relations")
                    continue
                count += 1
                for alias in ("n", "m"):
                    node = self._decode_projection(record[alias])
                    if node.id not in seen:
                        out.graph.node.append(node)
                        seen.add(node.id)
                out.graph.relation.append(
                    GraphRelation(
                        id=str(record["id"]),
                        source_id=str(record["source_id"]),
                        target_id=str(record["target_id"]),
                        type=str(record["type"]),
                    )
                )
            return out

        with self.driver.session() as session:
            # timeout 对齐 GraphSearchTimeout
            return session.execute_read(_work)

    def _decode_projection(self, props: dict[str, Any]) -> GraphNode:
        chunks = props.get("chunks") or []
        attrs = props.get("attributes") or []
        return GraphNode(
            id=str(props.get("id") or ""),
            name=str(props.get("name") or ""),
            knowledge_id=str(props.get("knowledge_id") or ""),
            chunks=[str(c) for c in chunks],
            attributes=[str(a) for a in attrs],
        )


def create_neo4j_driver(uri: str, user: str, password: str, *, retries: int = 30):
    neo4j = _require_neo4j()
    last_err: Exception | None = None
    for i in range(max(1, retries)):
        try:
            driver = neo4j.GraphDatabase.driver(uri, auth=(user, password))
            driver.verify_connectivity()
            return driver
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            logger.warning("neo4j connect attempt %s failed: %s", i + 1, exc)
            import time

            time.sleep(0.05 if retries <= 3 else 2.0)
    raise ConfigError(f"failed to connect neo4j after {retries} retries: {last_err}")
