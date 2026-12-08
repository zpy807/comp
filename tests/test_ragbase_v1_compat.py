"""Ragbase /api/v1 契约级复刻验证。"""
from __future__ import annotations

from pathlib import Path

from ragbase.docreader.parser import Parser, registry
from ragbase.services.chunk import ChunkService
from ragbase.services.knowledge import KnowledgeService
from ragbase.services.knowledge_base import KnowledgeBaseService
from ragbase.services.retriever import HybridSearchService
from ragbase.store.db import make_ragbase_session_factory
from ragbase.types.models import ParseStatus, SearchParams


def test_docreader_registry_matches_ragbase_engines():
    names = set(registry.get_engine_names())
    assert "builtin" in names and "markitdown" in names
    engines = {e["name"]: e for e in registry.list_engines()}
    assert "pdf" in engines["builtin"]["file_types"]
    assert "csv" in engines["markitdown"]["file_types"]
    doc = Parser().parse_file("a.md", "md", b"# Hello\n\nduty plan")
    assert "Hello" in doc.content


def test_knowledge_pipeline_and_hybrid_search(tmp_path: Path):
    from ragbase.services.quota import reset_tenant_quota

    reset_tenant_quota()
    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'wek.db').as_posix()}")
    with SessionLocal() as session:
        kb_svc = KnowledgeBaseService(session)
        kn_svc = KnowledgeService(session, file_store=None)
        # override file store root
        from common.adapters import LocalFileStore

        kn_svc.file_store = LocalFileStore(tmp_path / "files")
        kb = kb_svc.CreateKnowledgeBase("陆军知识库", kb_type="document", creator_id="admin")
        assert kb.type == "document"
        kn = kn_svc.CreateKnowledgeFromFile(
            kb.id,
            "duties.md",
            "年度军事训练计划由作训部门牵头。\n遗漏事项需要补报。".encode("utf-8"),
        )
        assert kn.parse_status == ParseStatus.PENDING
        kn = kn_svc.ProcessKnowledge(kn.id)
        assert kn.parse_status == ParseStatus.COMPLETED
        chunks = ChunkService(session).ListKnowledgeChunks(kn.id)
        assert chunks and chunks[0].knowledge_base_id == kb.id
        hits = HybridSearchService(session).HybridSearch(
            kb.id, SearchParams(query_text="军事训练", match_count=3)
        )
        assert hits and hits[0].knowledge_id == kn.id
        assert "match_type" in hits[0].to_dict()
        edited = ChunkService(session).UpdateChunk(chunks[0].id, chunks[0].content + "\n补", editor_id="admin")
        assert edited.content_revision == 1
        revs = ChunkService(session).ListChunkRevisions(chunks[0].id)
        assert revs
        session.commit()


def test_ragbase_v1_http_contract(tmp_path: Path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from ragbase.api.v1_routes import mount_ragbase_v1
    from ragbase.services.quota import reset_tenant_quota

    reset_tenant_quota()
    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'http.db').as_posix()}")
    app = FastAPI()
    mount_ragbase_v1(app, SessionLocal, tmp_path)
    c = TestClient(app)
    r = c.post("/api/v1/knowledge-bases", json={"name": "KB1", "type": "document"})
    assert r.status_code == 200 and r.json()["success"]
    kb_id = r.json()["data"]["id"]
    up = c.post(
        f"/api/v1/knowledge-bases/{kb_id}/knowledge/file",
        files={"file": ("t.md", b"# title\n\nkeyword duty", "text/markdown")},
    )
    assert up.status_code == 200, up.text
    assert up.json()["data"]["parse_status"] == "completed"
    kid = up.json()["data"]["id"]
    hs = c.post(
        f"/api/v1/knowledge-bases/{kb_id}/hybrid-search",
        json={"query_text": "duty", "match_count": 5},
    )
    assert hs.status_code == 200
    assert hs.json()["success"] and hs.json()["data"]
    chunks = c.get(f"/api/v1/chunks/{kid}")
    assert chunks.status_code == 200 and chunks.json()["data"]
    engines = c.get("/api/v1/parser/engines")
    assert any(e["name"] == "builtin" for e in engines.json()["data"])
    key = c.post(
        "/api/v1/tenant-api-keys",
        json={"name": "k1", "capabilities": ["retrieve", "ingest"]},
    )
    assert key.status_code == 200 and key.json()["data"]["api_key"].startswith("wk_")

    tools = c.get("/api/v1/agents/tools")
    assert tools.status_code == 200
    catalog = tools.json()["data"]
    names = {t["name"] for t in catalog["tools"]}
    assert {"search_knowledge", "read_document", "list_documents", "ask_user"} <= names
    defaults = catalog.get("default_allowed_tools") or catalog.get("default_tools")
    assert "search_knowledge" in defaults
    assert "ask_user" in defaults
    assert "switch_managed_tools" in catalog
    ks = c.post(
        "/api/v1/knowledge-search",
        json={"query_text": "duty", "knowledge_base_id": kb_id, "match_count": 3},
    )
    assert ks.status_code == 200 and ks.json()["data"]
    qa = c.post(
        "/api/v1/knowledge-chat",
        json={"query_text": "duty", "knowledge_base_id": kb_id},
    )
    assert qa.status_code == 200
    assert qa.json()["data"]["pipeline"][0] == "chunk_search"
    read = c.post(
        "/api/v1/agents/tools/run",
        json={"tool": "read_document", "args": {"knowledge_id": kid}},
    )
    assert read.status_code == 200 and read.json()["data"]["result"]["knowledge"]["id"] == kid
