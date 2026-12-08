"""Wiki 1:1 端口专项测试。"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ragbase.agent.tools.registry import ToolContext, build_registry
from ragbase.api.soft_compat_routes import mount_soft_compat
from ragbase.api.v1_routes import mount_ragbase_v1
from ragbase.services.knowledge import KnowledgeService
from ragbase.services.knowledge_base import KnowledgeBaseService
from ragbase.services.wiki import WikiService
from ragbase.store.db import make_ragbase_session_factory


def _app(tmp_path: Path):
    SessionLocal = make_ragbase_session_factory(
        f"sqlite:///{(tmp_path / 'wiki_parity.db').as_posix()}"
    )
    app = FastAPI()
    mount_soft_compat(app)
    mount_ragbase_v1(app, SessionLocal, tmp_path)
    return TestClient(app), SessionLocal


def _wiki_kb(session) -> str:
    kb = KnowledgeBaseService(session).CreateKnowledgeBase(
        "wiki-kb",
        indexing_strategy={
            "wiki_enabled": True,
            "vector_enabled": True,
            "keyword_enabled": True,
        },
        wiki_config={"auto_generate": True, "extraction_granularity": "standard"},
    )
    session.commit()
    return kb.id


def test_pages_crud_http_singular(tmp_path: Path):
    c, SessionLocal = _app(tmp_path)
    with SessionLocal() as session:
        kb_id = _wiki_kb(session)

    created = c.post(
        f"/api/v1/knowledgebase/{kb_id}/wiki/pages",
        json={
            "slug": "entity/acme",
            "title": "Acme",
            "page_type": "entity",
            "content": "Hello [[concept/rag|RAG]]",
            "summary": "A company",
        },
    )
    assert created.status_code == 200, created.text
    page = created.json()["data"]
    assert page["slug"] == "entity/acme"
    assert page["version"] == 1

    listed = c.get(f"/api/v1/knowledgebase/{kb_id}/wiki/pages")
    assert listed.status_code == 200
    body = listed.json()["data"]
    assert body["total"] >= 1
    assert any(p["slug"] == "entity/acme" for p in body["pages"])

    got = c.get(f"/api/v1/knowledgebase/{kb_id}/wiki/pages/entity/acme")
    assert got.status_code == 200
    assert got.json()["data"]["title"] == "Acme"

    updated = c.put(
        f"/api/v1/knowledgebase/{kb_id}/wiki/pages/entity/acme",
        json={"title": "Acme Corp", "version": 1},
    )
    assert updated.status_code == 200
    assert updated.json()["data"]["title"] == "Acme Corp"
    assert updated.json()["data"]["version"] == 2

    deleted = c.delete(f"/api/v1/knowledgebase/{kb_id}/wiki/pages/entity/acme")
    assert deleted.status_code == 200
    missing = c.get(f"/api/v1/knowledgebase/{kb_id}/wiki/pages/entity/acme")
    assert missing.status_code == 404


def test_optimistic_lock_409(tmp_path: Path):
    c, SessionLocal = _app(tmp_path)
    with SessionLocal() as session:
        kb_id = _wiki_kb(session)

    c.post(
        f"/api/v1/knowledgebase/{kb_id}/wiki/pages",
        json={"slug": "concept/rag", "title": "RAG", "page_type": "concept", "content": "x"},
    )
    bad = c.put(
        f"/api/v1/knowledgebase/{kb_id}/wiki/pages/concept/rag",
        json={"content": "y", "version": 99},
    )
    assert bad.status_code == 409
    detail = bad.json().get("detail") or bad.json()
    # FastAPI 把 detail 放在 JSON 里
    if isinstance(detail, dict):
        assert detail.get("current_version") == 1
    else:
        assert "conflict" in str(detail).lower() or "version" in str(detail).lower()


def test_folders_create_list_move_delete(tmp_path: Path):
    c, SessionLocal = _app(tmp_path)
    with SessionLocal() as session:
        kb_id = _wiki_kb(session)

    folder = c.post(
        f"/api/v1/knowledgebase/{kb_id}/wiki/folders",
        json={"parent_id": "", "name": "AI"},
    )
    assert folder.status_code == 200
    folder_id = folder.json()["data"]["id"]

    listed = c.get(f"/api/v1/knowledgebase/{kb_id}/wiki/folders")
    assert listed.status_code == 200
    folders = listed.json()["data"]["folders"]
    assert any(f["id"] == folder_id for f in folders)

    c.post(
        f"/api/v1/knowledgebase/{kb_id}/wiki/pages",
        json={"slug": "entity/foo", "title": "Foo", "page_type": "entity", "content": "hi"},
    )
    moved = c.put(
        f"/api/v1/knowledgebase/{kb_id}/wiki/move-page",
        json={"slug": "entity/foo", "folder_id": folder_id},
    )
    assert moved.status_code == 200
    assert moved.json()["data"]["folder_id"] == folder_id
    assert "AI" in (moved.json()["data"].get("wiki_path") or "")

    # 有页面时不能删
    blocked = c.delete(f"/api/v1/knowledgebase/{kb_id}/wiki/folders/{folder_id}")
    assert blocked.status_code == 409

    c.delete(f"/api/v1/knowledgebase/{kb_id}/wiki/pages/entity/foo")
    ok = c.delete(f"/api/v1/knowledgebase/{kb_id}/wiki/folders/{folder_id}")
    assert ok.status_code == 200


def test_revisions_and_revert(tmp_path: Path):
    c, SessionLocal = _app(tmp_path)
    with SessionLocal() as session:
        kb_id = _wiki_kb(session)

    c.post(
        f"/api/v1/knowledgebase/{kb_id}/wiki/pages",
        json={"slug": "entity/v", "title": "V1", "page_type": "entity", "content": "one"},
    )
    c.put(
        f"/api/v1/knowledgebase/{kb_id}/wiki/pages/entity/v",
        json={"content": "two", "version": 1},
    )
    revs = c.get(f"/api/v1/knowledgebase/{kb_id}/wiki/revisions/entity/v")
    assert revs.status_code == 200
    data = revs.json()["data"]
    assert data["current_version"] == 2
    assert data["total"] >= 1

    one = c.get(f"/api/v1/knowledgebase/{kb_id}/wiki/revisions/entity/v?version=1")
    assert one.status_code == 200
    assert one.json()["data"]["content"] == "one"

    bad = c.post(
        f"/api/v1/knowledgebase/{kb_id}/wiki/revert",
        json={"slug": "entity/v", "version": 2},
    )
    assert bad.status_code == 400

    reverted = c.post(
        f"/api/v1/knowledgebase/{kb_id}/wiki/revert",
        json={"slug": "entity/v", "version": 1},
    )
    assert reverted.status_code == 200
    assert reverted.json()["data"]["content"] == "one"
    assert reverted.json()["data"]["version"] == 3
    assert reverted.json()["data"]["last_edit_source"] == "revert"


def test_search_stats_index_graph_rebuild(tmp_path: Path):
    c, SessionLocal = _app(tmp_path)
    with SessionLocal() as session:
        kb_id = _wiki_kb(session)

    c.post(
        f"/api/v1/knowledgebase/{kb_id}/wiki/pages",
        json={
            "slug": "entity/acme",
            "title": "Acme",
            "page_type": "entity",
            "content": "See [[concept/rag|RAG]]",
            "summary": "company",
        },
    )
    c.post(
        f"/api/v1/knowledgebase/{kb_id}/wiki/pages",
        json={
            "slug": "concept/rag",
            "title": "RAG",
            "page_type": "concept",
            "content": "Retrieval",
            "summary": "technique",
        },
    )
    rebuilt = c.post(f"/api/v1/knowledgebase/{kb_id}/wiki/rebuild-links", json={})
    assert rebuilt.status_code == 200

    got = c.get(f"/api/v1/knowledgebase/{kb_id}/wiki/pages/concept/rag")
    assert "entity/acme" in (got.json()["data"].get("in_links") or [])

    search = c.get(f"/api/v1/knowledgebase/{kb_id}/wiki/search?q=RAG")
    assert search.status_code == 200
    assert any(p["slug"] == "concept/rag" for p in search.json()["data"])

    stats = c.get(f"/api/v1/knowledgebase/{kb_id}/wiki/stats")
    assert stats.status_code == 200
    assert stats.json()["data"]["total_pages"] >= 2

    index = c.get(f"/api/v1/knowledgebase/{kb_id}/wiki/index")
    assert index.status_code == 200
    assert "groups" in index.json()["data"]

    graph = c.get(f"/api/v1/knowledgebase/{kb_id}/wiki/graph")
    assert graph.status_code == 200
    g = graph.json()["data"]
    assert len(g["nodes"]) >= 2
    assert any(e["source"] == "entity/acme" and e["target"] == "concept/rag" for e in g["edges"])


def test_issues_service_and_status_http(tmp_path: Path):
    c, SessionLocal = _app(tmp_path)
    with SessionLocal() as session:
        kb_id = _wiki_kb(session)
        WikiService(session).CreatePage(
            kb_id,
            {
                "slug": "entity/x",
                "title": "X",
                "page_type": "entity",
                "content": "body",
            },
            record_activity=False,
        )
        issue = WikiService(session).FlagIssue(
            slug="entity/x",
            knowledge_base_id=kb_id,
            issue_type="conflict",
            description="数据冲突",
        )
        session.commit()
        issue_id = issue["id"]
        assert issue["status"] == "pending"

    listed = c.get(f"/api/v1/knowledgebase/{kb_id}/wiki/issues?slug=entity/x")
    assert listed.status_code == 200
    assert any(i["id"] == issue_id for i in listed.json()["data"])

    updated = c.put(
        f"/api/v1/knowledgebase/{kb_id}/wiki/issues/{issue_id}/status",
        json={"status": "resolved"},
    )
    assert updated.status_code == 200
    assert updated.json()["data"]["status"] == "resolved"


def test_process_knowledge_wiki_ingest_and_cleanup(tmp_path: Path, monkeypatch):
    SessionLocal = make_ragbase_session_factory(
        f"sqlite:///{(tmp_path / 'wiki_ingest.db').as_posix()}"
    )

    def fake_chat(messages):
        text = messages[-1]["content"] if messages else ""
        if "lightweight candidate" in text or "candidate set" in text:
            return json.dumps(
                {
                    "entities": [
                        {
                            "name": "Acme",
                            "slug": "entity/acme",
                            "aliases": [],
                            "description": "A company",
                            "details": "Founded 2020",
                        }
                    ],
                    "concepts": [],
                }
            )
        return json.dumps(
            {
                "pages": [
                    {
                        "slug": "entity/acme",
                        "title": "Acme",
                        "page_type": "entity",
                        "summary": "A company",
                        "content": "Acme Corp",
                        "aliases": [],
                        "source_refs": [],
                    }
                ]
            }
        )

    KnowledgeService._wiki_chat_fn = fake_chat
    try:
        with SessionLocal() as session:
            kb = KnowledgeBaseService(session).CreateKnowledgeBase(
                "ingest-kb",
                indexing_strategy={"wiki_enabled": True, "vector_enabled": True},
                wiki_config={"auto_generate": True},
            )
            session.commit()
            kb_id = kb.id
            store_dir = tmp_path / "files"
            store_dir.mkdir()
            from common.adapters import LocalFileStore

            kn = KnowledgeService(session, LocalFileStore(store_dir))
            # 写一份极简文本知识，走 ProcessKnowledge
            from ragbase.store.db import RagbaseKnowledge
            from ragbase.services.util import new_id
            from common.models import _utcnow

            kid = new_id()
            row = RagbaseKnowledge(
                id=kid,
                knowledge_base_id=kb_id,
                tenant_id=1,
                title="doc1",
                file_name="doc1.txt",
                file_type="txt",
                file_size=20,
                parse_status="pending",
                metadata_json={},
                created_at=_utcnow(),
                updated_at=_utcnow(),
            )
            session.add(row)
            session.flush()
            # 直接塞分块后调用 wiki 钩子，避免完整解析依赖
            from ragbase.store.db import RagbaseChunk

            session.add(
                RagbaseChunk(
                    id=new_id(),
                    knowledge_id=kid,
                    knowledge_base_id=kb_id,
                    content="Acme is a company about RAG.",
                    chunk_index=0,
                    index_status="ready",
                )
            )
            session.flush()
            from ragbase.store.db import RagbaseKnowledgeBase

            kb_row = session.get(RagbaseKnowledgeBase, kb_id)
            KnowledgeService(session, LocalFileStore(store_dir))._maybe_wiki_ingest(row, kb_row)
            session.commit()

            pages = WikiService(session).ListPages(kb_id)
            slugs = {p["slug"] for p in pages["pages"]}
            assert "entity/acme" in slugs
            assert any(s.startswith("summary/") for s in slugs)

            KnowledgeService(session, LocalFileStore(store_dir)).DeleteKnowledge(kid)
            session.commit()
            after = WikiService(session).ListPages(kb_id)
            # summary 页应被软删
            assert not any(p["slug"].startswith("summary/") for p in after["pages"])
    finally:
        KnowledgeService._wiki_chat_fn = None


def test_agent_wiki_roundtrip_title_compat(tmp_path: Path):
    SessionLocal = make_ragbase_session_factory(
        f"sqlite:///{(tmp_path / 'wiki_agent.db').as_posix()}"
    )
    reg = build_registry(["wiki_write_page", "wiki_search", "wiki_read_page"])
    with SessionLocal() as session:
        ctx = ToolContext(session=session, access_level="auto_write", knowledge_base_ids=["kb1"])
        w = reg.execute(
            ctx,
            "wiki_write_page",
            {"title": "入门", "content": "这是 wiki 正文", "knowledge_base_id": "kb1"},
        )
        assert w.success, w.error
        assert (w.data or {}).get("slug")
        assert (w.data or {}).get("title") == "入门"
        s = reg.execute(ctx, "wiki_search", {"query": "wiki", "knowledge_base_id": "kb1"})
        assert s.success
        assert "入门" in s.output
        page_id = (w.data or {}).get("id")
        r = reg.execute(ctx, "wiki_read_page", {"page_id": page_id})
        assert r.success
        assert "wiki 正文" in r.output
        session.commit()


def test_kb_missing_404(tmp_path: Path):
    c, _ = _app(tmp_path)
    r = c.get("/api/v1/knowledgebase/missing/wiki/pages")
    assert r.status_code == 404


def test_lint_and_auto_fix_broken_link(tmp_path: Path):
    c, SessionLocal = _app(tmp_path)
    with SessionLocal() as session:
        kb_id = _wiki_kb(session)

    c.post(
        f"/api/v1/knowledgebase/{kb_id}/wiki/pages",
        json={
            "slug": "entity/acme",
            "title": "Acme",
            "page_type": "entity",
            "content": "See [[entity/missing-page|Missing]] for details. " + ("x" * 60),
        },
    )
    lint = c.get(f"/api/v1/knowledgebase/{kb_id}/wiki/lint")
    assert lint.status_code == 200, lint.text
    issues = lint.json()["data"]["issues"]
    assert any(i["type"] == "broken_link" for i in issues)

    fixed = c.post(f"/api/v1/knowledgebase/{kb_id}/wiki/auto-fix", json={})
    assert fixed.status_code == 200, fixed.text
    assert fixed.json()["data"]["fixed"] >= 1
    after = c.get(f"/api/v1/knowledgebase/{kb_id}/wiki/lint").json()["data"]["issues"]
    assert not any(
        i["type"] == "broken_link" and i.get("target_slug") == "entity/missing-page"
        for i in after
    )
