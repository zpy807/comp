"""知识图谱 1:1 端口专项测试。"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ragbase.agent.tools.graph_tools import query_knowledge_graph, seed_entity, seed_relation
from ragbase.agent.tools.registry import ToolContext, build_registry
from ragbase.api.model_routes import mount_model_routes
from ragbase.api.soft_compat_routes import mount_soft_compat
from ragbase.api.v1_routes import mount_ragbase_v1
from ragbase.graph.client import reset_memory_repository
from ragbase.graph.config import graph_database_engine, neo4j_enabled
from ragbase.graph.kb_flags import is_graph_enabled
from ragbase.graph.memory import MemoryGraphRepository
from ragbase.graph.repository import (
    NullGraphRepository,
    get_graph_repository,
    reset_graph_repository,
    set_graph_repository,
)
from ragbase.graph.types import GraphData, GraphNode, GraphRelation, NameSpace
from ragbase.services.knowledge import KnowledgeService
from ragbase.services.knowledge_base import IsGraphEnabled, KnowledgeBaseService
from ragbase.services.util import new_id
from ragbase.store.db import RagbaseChunk, make_ragbase_session_factory


@pytest.fixture(autouse=True)
def _graph_env_isolation(monkeypatch):
    monkeypatch.delenv("NEO4J_ENABLE", raising=False)
    monkeypatch.delenv("RAGBASE_GRAPH_BACKEND", raising=False)
    reset_graph_repository()
    reset_memory_repository()
    KnowledgeService._graph_chat_fn = None
    yield
    KnowledgeService._graph_chat_fn = None
    reset_graph_repository()
    monkeypatch.delenv("NEO4J_ENABLE", raising=False)
    monkeypatch.delenv("RAGBASE_GRAPH_BACKEND", raising=False)


def _app(tmp_path: Path) -> tuple[TestClient, any]:
    SessionLocal = make_ragbase_session_factory(
        f"sqlite:///{(tmp_path / 'graph_parity.db').as_posix()}"
    )
    app = FastAPI()
    mount_soft_compat(app)
    mount_ragbase_v1(app, SessionLocal, tmp_path)
    mount_model_routes(app, SessionLocal, tmp_path)
    return TestClient(app), SessionLocal


def test_neo4j_disabled_system_info_and_graph_search_503(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("NEO4J_ENABLE", raising=False)
    monkeypatch.delenv("RAGBASE_GRAPH_BACKEND", raising=False)
    reset_graph_repository()
    assert neo4j_enabled() is False
    assert graph_database_engine() == "Not Enabled"

    c, SessionLocal = _app(tmp_path)
    info = c.get("/api/v1/system/info").json()["data"]
    assert info["graph_database_engine"] == "Not Enabled"

    with SessionLocal() as session:
        kb = KnowledgeBaseService(session).CreateKnowledgeBase(
            "g1",
            indexing_strategy={"graph_enabled": True, "vector_enabled": True, "keyword_enabled": True},
            extract_config={"enabled": True, "nodes": [{"name": "Person"}], "relations": ["knows"]},
        )
        session.commit()
        kb_id = kb.id

    r = c.post(f"/api/v1/knowledge-bases/{kb_id}/graph-search", json={"query": "Alice"})
    assert r.status_code == 503


def test_memory_backend_add_search_del(monkeypatch):
    monkeypatch.setenv("RAGBASE_GRAPH_BACKEND", "memory")
    reset_graph_repository()
    repo = get_graph_repository()
    assert isinstance(repo, MemoryGraphRepository)
    ns = NameSpace(knowledge_base="kb1", knowledge="k1")
    repo.AddGraph(
        ns,
        [
            GraphData(
                node=[
                    GraphNode(name="Alice", chunks=["c1"], attributes=["person"]),
                    GraphNode(name="Bob", chunks=["c2"], attributes=["person"]),
                ],
                relation=[GraphRelation(node1="Alice", node2="Bob", type="knows")],
            )
        ],
    )
    got = repo.SearchNode(NameSpace(knowledge_base="kb1"), ["Alice"])
    assert got is not None
    names = {n.name for n in got.node}
    assert "Alice" in names and "Bob" in names
    assert any(r.type == "knows" for r in got.relation)

    repo.DelGraph([ns])
    empty = repo.SearchNode(NameSpace(knowledge_base="kb1"), ["Alice"])
    assert empty is not None
    assert not empty.node


def test_is_graph_enabled_dual_switch():
    assert is_graph_enabled(None) is False
    assert (
        is_graph_enabled(
            {
                "indexing_strategy": {"graph_enabled": True},
                "extract_config": {"enabled": True},
            }
        )
        is True
    )
    assert (
        is_graph_enabled(
            {
                "indexing_strategy": {"graph_enabled": True},
                "extract_config": {"enabled": False},
            }
        )
        is False
    )
    # legacy：仅 extract_config.enabled 时读路径同步 graph_enabled
    kb = {
        "indexing_strategy": {"graph_enabled": False},
        "extract_config": {"enabled": True},
    }
    assert is_graph_enabled(kb) is True
    assert IsGraphEnabled(kb) is True


def test_process_knowledge_extract_and_delete(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("RAGBASE_GRAPH_BACKEND", "memory")
    reset_graph_repository()
    repo = reset_memory_repository()
    set_graph_repository(repo)

    def fake_chat(_messages):
        return json.dumps(
            [
                {"entity": "Alice", "entity_attributes": ["person"]},
                {"entity": "Bob", "entity_attributes": ["person"]},
                {
                    "relation_source": "Alice",
                    "relation": "knows",
                    "relation_target": "Bob",
                },
            ]
        )

    KnowledgeService._graph_chat_fn = fake_chat
    SessionLocal = make_ragbase_session_factory(
        f"sqlite:///{(tmp_path / 'proc.db').as_posix()}"
    )
    from common.adapters import LocalFileStore

    with SessionLocal() as session:
        kb = KnowledgeBaseService(session).CreateKnowledgeBase(
            "kg-kb",
            indexing_strategy={
                "graph_enabled": True,
                "vector_enabled": True,
                "keyword_enabled": True,
            },
            extract_config={
                "enabled": True,
                "tags": ["knows"],
                "nodes": [{"name": "Person"}],
                "relations": ["knows"],
            },
        )
        kn_svc = KnowledgeService(session, LocalFileStore(tmp_path / "files"))
        kn = kn_svc.CreateKnowledgeFromFile(
            kb.id,
            "people.md",
            "Alice knows Bob from school.".encode("utf-8"),
        )
        kn = kn_svc.ProcessKnowledge(kn.id)
        assert kn.parse_status == "completed"
        # 直接查库确认抽取结果写进了图谱
        got = repo.SearchNode(NameSpace(knowledge_base=kb.id), ["Alice"])
        assert got and any(n.name == "Alice" for n in got.node)

        kn_svc.DeleteKnowledge(kn.id)
        session.commit()
        cleared = repo.SearchNode(NameSpace(knowledge_base=kb.id), ["Alice"])
        assert cleared is not None
        assert not cleared.node


def test_graph_search_happy_path_with_evidence(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("RAGBASE_GRAPH_BACKEND", "memory")
    reset_graph_repository()
    repo = reset_memory_repository()
    set_graph_repository(repo)

    c, SessionLocal = _app(tmp_path)
    with SessionLocal() as session:
        kb = KnowledgeBaseService(session).CreateKnowledgeBase(
            "search-kb",
            indexing_strategy={
                "graph_enabled": True,
                "vector_enabled": True,
                "keyword_enabled": True,
            },
            extract_config={"enabled": True, "nodes": [{"name": "Person"}], "relations": ["knows"]},
        )
        chunk_id = new_id()
        kn_id = new_id()
        from ragbase.store.db import RagbaseKnowledge

        session.add(
            RagbaseKnowledge(
                id=kn_id,
                knowledge_base_id=kb.id,
                title="People Doc",
                file_name="people.md",
                parse_status="completed",
                enable_status="enabled",
            )
        )
        session.add(
            RagbaseChunk(
                id=chunk_id,
                tenant_id=1,
                knowledge_id=kn_id,
                knowledge_base_id=kb.id,
                content="Alice knows Bob.",
                chunk_index=0,
                is_enabled=True,
                chunk_type="text",
            )
        )
        repo.AddGraph(
            NameSpace(knowledge_base=kb.id, knowledge=kn_id),
            [
                GraphData(
                    node=[
                        GraphNode(name="Alice", chunks=[chunk_id], attributes=["person"]),
                        GraphNode(name="Bob", chunks=[chunk_id], attributes=["person"]),
                    ],
                    relation=[GraphRelation(node1="Alice", node2="Bob", type="knows")],
                )
            ],
        )
        session.commit()
        kb_id = kb.id

    r = c.post(
        f"/api/v1/knowledge-bases/{kb_id}/graph-search",
        json={"query": "Alice", "max_nodes": 10, "max_relations": 10, "max_source_chunks": 10},
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["entities"]
    assert data["relationships"]
    assert data["source_chunks"]
    assert any(e["name"] == "Alice" for e in data["entities"])


def test_query_knowledge_graph_tool(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("RAGBASE_GRAPH_BACKEND", "memory")
    reset_graph_repository()
    repo = reset_memory_repository()
    set_graph_repository(repo)

    SessionLocal = make_ragbase_session_factory(
        f"sqlite:///{(tmp_path / 'tool.db').as_posix()}"
    )
    with SessionLocal() as session:
        a = seed_entity(session, name="Alice", entity_type="person", knowledge_base_id="kb-g")
        b = seed_entity(session, name="Bob", entity_type="person", knowledge_base_id="kb-g")
        seed_relation(
            session,
            from_entity_id=a["id"],
            to_entity_id=b["id"],
            relation_type="knows",
            knowledge_base_id="kb-g",
        )
        session.commit()
        ctx = ToolContext(session=session, knowledge_base_ids=["kb-g"])
        r = query_knowledge_graph(ctx, {"query": "Alice", "knowledge_base_id": "kb-g"})
        assert r.success
        data = r.data or {}
        assert data.get("display_type") == "graph_query_results"
        assert data.get("entities")
        assert data.get("relations")


def test_initialization_extract_endpoints(tmp_path: Path):
    c, _ = _app(tmp_path)
    r1 = c.post(
        "/api/v1/initialization/extract/fabri-tag",
        json={},
    )
    assert r1.status_code == 200
    assert r1.json()["data"]["tags"]

    r2 = c.post(
        "/api/v1/initialization/extract/fabri-text",
        json={"tags": ["Person", "Event"], "model_id": ""},
    )
    assert r2.status_code == 200
    assert r2.json()["data"]["text"]

    r3 = c.post(
        "/api/v1/initialization/extract/text-relation",
        json={
            "text": "Alice works with Bob on the project.",
            "tags": ["works_with"],
            "model_id": "",
        },
    )
    assert r3.status_code == 200, r3.text
    body = r3.json()["data"]
    assert body.get("nodes")
    assert body.get("relations")


def test_null_repo_search_graph_is_none():
    set_graph_repository(NullGraphRepository())
    assert get_graph_repository().SearchGraph(NameSpace(knowledge_base="x"), "q") is None


def test_hybrid_search_merges_graph_hits(tmp_path: Path, monkeypatch):
    """检索侧 GraphRAG：启用图谱的库会把 SearchNode 证据分块并入 HybridSearch。"""
    monkeypatch.setenv("RAGBASE_GRAPH_BACKEND", "memory")
    reset_graph_repository()
    repo = reset_memory_repository()
    set_graph_repository(repo)

    from common.adapters import LocalFileStore
    from ragbase.services.retriever import HybridSearchService
    from ragbase.types.models import SearchParams

    SessionLocal = make_ragbase_session_factory(
        f"sqlite:///{(tmp_path / 'hybrid_graph.db').as_posix()}"
    )
    with SessionLocal() as session:
        kb = KnowledgeBaseService(session).CreateKnowledgeBase(
            "hybrid-g",
            indexing_strategy={
                "graph_enabled": True,
                "vector_enabled": True,
                "keyword_enabled": True,
            },
            extract_config={
                "enabled": True,
                "nodes": [{"name": "Person"}],
                "relations": ["knows"],
            },
        )
        kn_svc = KnowledgeService(session, LocalFileStore(tmp_path / "files"))
        kn = kn_svc.CreateKnowledgeFromFile(
            kb.id,
            "rel.md",
            "Alice knows Bob from school and they work together.".encode("utf-8"),
        )
        kn = kn_svc.ProcessKnowledge(kn.id)
        chunks = (
            session.query(RagbaseChunk)
            .filter_by(knowledge_id=kn.id)
            .filter(RagbaseChunk.deleted_at.is_(None))
            .all()
        )
        assert chunks
        cid = chunks[0].id
        repo.AddGraph(
            NameSpace(knowledge_base=kb.id, knowledge=kn.id),
            [
                GraphData(
                    node=[
                        GraphNode(name="Alice", chunks=[cid], attributes=["person"]),
                        GraphNode(name="Bob", chunks=[cid], attributes=["person"]),
                    ],
                    relation=[GraphRelation(node1="Alice", node2="Bob", type="knows")],
                )
            ],
        )
        session.commit()

        hits = HybridSearchService(session).HybridSearch(
            kb.id, SearchParams(query_text="Alice", match_count=10)
        )
        ids = {h.id for h in hits}
        assert cid in ids
