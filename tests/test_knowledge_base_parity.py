# -*- coding: utf-8 -*-
"""Knowledge base parity tests against Ragbase docs/source contracts."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from common.adapters import LocalFileStore
from ragbase.api.knowledge_mgmt_routes import mount_knowledge_mgmt
from ragbase.api.v1_routes import mount_ragbase_v1
from ragbase.services.knowledge import KnowledgeService
from ragbase.services.knowledge_base import KnowledgeBaseService
from ragbase.services.tag import TagService
from ragbase.store.db import make_ragbase_session_factory
from ragbase.types.folder import normalize_knowledge_folder_path, rewrite_folder_prefix
from ragbase.types.models import KnowledgeListFilter


def _app(tmp_path: Path):
    from ragbase.services.quota import reset_tenant_quota

    reset_tenant_quota()
    SessionLocal = make_ragbase_session_factory(
        f"sqlite:///{(tmp_path / 'kb.db').as_posix()}"
    )
    app = FastAPI()
    mount_ragbase_v1(app, SessionLocal, tmp_path)
    mount_knowledge_mgmt(app, SessionLocal, tmp_path)
    return app, SessionLocal


def test_folder_path_helpers():
    assert normalize_knowledge_folder_path("docs/../spec/./a") == "docs/spec/a"
    assert rewrite_folder_prefix("docs/spec/a", "docs", "archive") == "archive/spec/a"


def test_kb_config_tags_folders_activity_spans_copy_move(tmp_path: Path):
    app, _SessionLocal = _app(tmp_path)
    c = TestClient(app)

    created = c.post(
        "/api/v1/knowledge-bases",
        json={"name": "docs-kb", "type": "document", "description": "d1"},
    )
    assert created.status_code == 200
    kb_id = created.json()["data"]["id"]

    upd = c.put(
        f"/api/v1/knowledge-bases/{kb_id}",
        json={
            "chunking_config": {
                "chunk_size": 256,
                "chunk_overlap": 40,
                "separators": ["\n\n"],
            },
            "indexing_strategy": {
                "vector_enabled": True,
                "keyword_enabled": True,
                "wiki_enabled": False,
                "graph_enabled": False,
            },
            "auto_tag_config": {"enabled": True, "max_tags": 2, "skip_if_tagged": True},
            "image_processing_config": {"image_vector_enabled": False},
        },
    )
    assert upd.status_code == 200
    body = upd.json()["data"]
    assert body["chunking_config"]["chunk_size"] == 256
    assert body["indexing_strategy"]["vector_enabled"] is True

    tag = c.post(
        f"/api/v1/knowledge-bases/{kb_id}/tags",
        json={"name": "drill", "color": "#336699"},
    )
    assert tag.status_code == 200, tag.text
    tag_id = tag.json()["data"]["id"]
    tags = c.get(f"/api/v1/knowledge-bases/{kb_id}/tags")
    assert tags.status_code == 200 and tags.json()["total"] == 1

    content = "# drill plan\n\nannual military training.\n"
    up = c.post(
        f"/api/v1/knowledge-bases/{kb_id}/knowledge/file",
        data={"folder_path": "docs/spec"},
        files={"file": ("plan.md", content.encode("utf-8"), "text/markdown")},
    )
    assert up.status_code == 200, up.text
    kid = up.json()["data"]["id"]
    assert up.json()["data"]["parse_status"] == "completed"
    assert up.json()["data"]["folder_path"] == "docs/spec"

    put_tags = c.put("/api/v1/knowledge/tags", json={kid: [tag_id]})
    assert put_tags.status_code == 200

    listed = c.get(
        f"/api/v1/knowledge-bases/{kb_id}/knowledge",
        params={"folder_path": "docs/spec", "tag_ids": tag_id, "keyword": "plan"},
    )
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["data"][0]["tags"]

    folders = c.get(f"/api/v1/knowledge-bases/{kb_id}/knowledge/folders")
    paths = {f["path"] for f in folders.json()["data"]}
    assert "docs" in paths and "docs/spec" in paths
    renamed = c.put(
        f"/api/v1/knowledge-bases/{kb_id}/knowledge/folders",
        json={"from": "docs", "to": "archive"},
    )
    assert renamed.status_code == 200 and renamed.json()["data"]["updated"] >= 1
    detail = c.get(f"/api/v1/knowledge/{kid}")
    assert detail.json()["data"]["folder_path"] == "archive/spec"

    spans = c.get(f"/api/v1/knowledge/{kid}/spans")
    assert spans.status_code == 200
    payload = spans.json()["data"]
    assert payload["has_trace"] is True
    stages = {s["stage"] for s in payload["spans"]}
    assert "docreader" in stages
    assert "chunking" in stages
    assert "embedding" in stages
    assert "multimodal" in stages
    assert "postprocess" in stages
    # 时间线根下应能对上前端固定五阶段（含旧数据别名后的补齐）
    child_names = {c["name"] for c in (payload.get("trace") or {}).get("children") or []}
    assert {"docreader", "chunking", "embedding", "multimodal", "postprocess"} <= child_names

    act = c.get(f"/api/v1/knowledge-bases/{kb_id}/activity")
    assert act.status_code == 200
    assert act.json()["items"] or act.json()["data"]
    denied = c.get(
        f"/api/v1/knowledge-bases/{kb_id}/activity",
        headers={"X-API-Key": "wk_fake"},
    )
    assert denied.status_code == 403

    meta = c.put(
        f"/api/v1/knowledge/{kid}",
        json={
            "custom_metadata": {"dept": "ops", "level": "internal"},
            "description": "summary",
        },
    )
    assert meta.status_code == 200
    assert meta.json()["data"]["custom_metadata"]["dept"] == "ops"

    dup = c.post(f"/api/v1/knowledge-bases/{kb_id}/duplicate")
    assert dup.status_code == 200
    dup_id = dup.json()["data"]["id"]
    dup_list = c.get(
        f"/api/v1/knowledge-bases/{dup_id}/knowledge",
        params={"page": 1, "page_size": 10},
    )
    assert dup_list.json()["total"] == 0

    copy = c.post("/api/v1/knowledge-bases/copy", json={"source_id": kb_id})
    assert copy.status_code == 200
    copy_kb = copy.json()["data"]["knowledge_base_id"]
    copy_list = c.get(f"/api/v1/knowledge-bases/{copy_kb}/knowledge")
    assert copy_list.json()["total"] >= 1

    target = c.post("/api/v1/knowledge-bases", json={"name": "target-kb", "type": "document"})
    target_id = target.json()["data"]["id"]
    targets = c.get(f"/api/v1/knowledge-bases/{kb_id}/move-targets")
    assert any(x["id"] == target_id for x in targets.json()["data"])
    moved = c.post(
        "/api/v1/knowledge/move",
        json={"ids": [kid], "target_kb_id": target_id, "mode": "reuse_vectors"},
    )
    assert moved.status_code == 200, moved.text

    up2 = c.post(
        f"/api/v1/knowledge-bases/{target_id}/knowledge/file",
        files={"file": ("a.md", b"hello", "text/markdown")},
    )
    kid2 = up2.json()["data"]["id"]
    z = c.post(
        f"/api/v1/knowledge-bases/{target_id}/knowledge/batch-download",
        json={"ids": [kid2]},
    )
    assert z.status_code == 200
    assert z.headers["content-type"].startswith("application/zip")

    gal = c.get(f"/api/v1/knowledge-bases/{kb_id}/gallery-config")
    assert gal.status_code == 200

    profile = c.post(f"/api/v1/knowledge-bases/{copy_kb}/profile/generate")
    assert profile.status_code == 200
    assert profile.json()["data"]["generated_profile"]["status"] in ("ready", "empty")

    hk = c.post("/api/v1/system/knowledge/housekeeping", json={"stall_minutes": 20})
    assert hk.status_code == 200


def test_list_filter_and_batch_delete_service(tmp_path: Path):
    SessionLocal = make_ragbase_session_factory(
        f"sqlite:///{(tmp_path / 'svc.db').as_posix()}"
    )
    with SessionLocal() as session:
        kb = KnowledgeBaseService(session).CreateKnowledgeBase("S")
        kn = KnowledgeService(session, LocalFileStore(tmp_path / "files"))
        tags = TagService(session)
        a = kn.CreateKnowledgeFromFile(kb.id, "a.md", b"alpha", folder_path="x")
        b = kn.CreateKnowledgeFromFile(kb.id, "b.md", b"beta", folder_path="x/y")
        kn.ProcessKnowledge(a.id)
        kn.ProcessKnowledge(b.id)
        tag = tags.CreateTag(kb.id, "t1")
        tags.ReplaceKnowledgeTags(a.id, [tag.id])

        _rows, total = kn.ListKnowledge(
            kb.id,
            flt=KnowledgeListFilter(
                folder_path="x", folder_recursive=True, page=1, page_size=10
            ),
        )
        assert total == 2
        rows2, total2 = kn.ListKnowledge(
            kb.id, flt=KnowledgeListFilter(folder_path="x", page=1, page_size=10)
        )
        assert total2 == 1 and rows2[0].id == a.id
        _rows3, total3 = kn.ListKnowledge(
            kb.id, flt=KnowledgeListFilter(tag_ids=[tag.id], page=1, page_size=10)
        )
        assert total3 == 1

        out = kn.BatchDeleteKnowledge(kb.id, [a.id, b.id])
        assert out["deleted"] == 2
        session.commit()


def test_chunk_edit_gates_faq_quota_search_preview(tmp_path: Path):
    from ragbase.services.chunk import ChunkConflictError, ChunkService
    from ragbase.services.faq import FAQService
    from ragbase.services.preview_security import preview_headers_and_media
    from ragbase.services.quota import ensure_quota, set_tenant_quota
    from ragbase.services.retriever import HybridSearchService
    from ragbase.types.models import SearchParams

    app, SessionLocal = _app(tmp_path)
    c = TestClient(app)

    # preview security: html forced to octet-stream + attachment
    media, disp, headers = preview_headers_and_media("html", "x.html")
    assert media == "application/octet-stream"
    assert disp.startswith("attachment")
    assert headers.get("X-Content-Type-Options") == "nosniff"
    # 中文文件名必须走 filename*，否则响应头 latin-1 编码会 500
    _, cn_disp, _ = preview_headers_and_media("docx", "图像识别相关需求.docx")
    assert "filename*=UTF-8''" in cn_disp
    assert cn_disp.encode("latin-1")

    # FAQ CRUD + search
    faq_kb = c.post("/api/v1/knowledge-bases", json={"name": "faq", "type": "faq"})
    assert faq_kb.status_code == 200
    fid = faq_kb.json()["data"]["id"]
    entry = c.post(
        f"/api/v1/knowledge-bases/{fid}/faq/entry",
        json={"question": "what is drill", "answer": "annual training", "negative_questions": ["weather"]},
    )
    assert entry.status_code == 200, entry.text
    hits = c.post(
        f"/api/v1/knowledge-bases/{fid}/faq/search",
        json={"query_text": "drill", "match_count": 3},
    )
    assert hits.status_code == 200 and hits.json()["data"]

    # chunk optimistic lock + text-only
    with SessionLocal() as session:
        kb = KnowledgeBaseService(session).CreateKnowledgeBase("doc")
        kn = KnowledgeService(session, LocalFileStore(tmp_path / "files2"))
        doc = kn.CreateKnowledgeFromFile(kb.id, "t.md", b"hello world")
        kn.ProcessKnowledge(doc.id)
        chunk = ChunkService(session)
        rows = chunk.ListKnowledgeChunks(doc.id)
        assert rows
        ch = rows[0]
        try:
            chunk.UpdateChunk(ch.id, "x", expected_revision=ch.content_revision + 9)
            assert False, "expected conflict"
        except ChunkConflictError:
            pass
        edited = chunk.UpdateChunk(
            ch.id, "hello world patched", expected_revision=ch.content_revision
        )
        assert edited.content_revision == ch.content_revision + 1
        session.commit()

        # indexing_strategy keyword off
        KnowledgeBaseService(session).UpdateKnowledgeBase(
            kb.id, {"indexing_strategy": {"vector_enabled": True, "keyword_enabled": False}}
        )
        hits2 = HybridSearchService(session).HybridSearch(
            kb.id, SearchParams(query_text="patched", match_count=3)
        )
        assert hits2  # vector still works
        session.commit()

        # quota hard reject（测完立刻恢复，避免污染其它用例）
        set_tenant_quota(1, storage_quota=10)
        try:
            ensure_quota(session, 1, 100)
            assert False, "quota should fail"
        except ValueError as exc:
            assert "quota" in str(exc)
        from ragbase.services.quota import reset_tenant_quota

        reset_tenant_quota(1)

        # move gate: reuse_vectors needs same store
        other = KnowledgeBaseService(session).CreateKnowledgeBase(
            "other", vector_store_id="store-b"
        )
        kb_row = KnowledgeBaseService(session)._get(kb.id)
        other_row = KnowledgeBaseService(session)._get(other.id)
        assert KnowledgeBaseService(session).SharesStoreWith(kb_row, other_row) is False
        targets = KnowledgeBaseService(session).ListMoveTargets(kb.id, mode="reuse_vectors")
        assert all(t.id != other.id for t in targets)
        session.commit()


def test_chunk_edit_gates_match_official(tmp_path: Path):
    """对照 UpdateDocumentChunk：可编辑类型 / 空内容 / 禁增图 / OCR 回写 / 删图停用子块。"""
    import json

    from ragbase.services.chunk import ChunkService
    from ragbase.services.util import new_id
    from ragbase.store.db import RagbaseChunk

    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'chunk-edit.db').as_posix()}")
    with SessionLocal() as session:
        kb = KnowledgeBaseService(session).CreateKnowledgeBase("edit-kb")
        parent_id = new_id()
        ocr_id = new_id()
        faq_id = new_id()
        session.add(
            RagbaseChunk(
                id=parent_id,
                tenant_id=1,
                knowledge_id="kn-1",
                knowledge_base_id=kb.id,
                content="see ![a](http://img/a.png) here",
                source_content="see ![a](http://img/a.png) here",
                chunk_type="text",
                content_revision=0,
            )
        )
        session.add(
            RagbaseChunk(
                id=ocr_id,
                tenant_id=1,
                knowledge_id="kn-1",
                knowledge_base_id=kb.id,
                content="old ocr",
                chunk_type="image_ocr",
                parent_chunk_id=parent_id,
                content_revision=0,
                metadata_json={
                    "image_url": "http://img/a.png",
                    "image_info": json.dumps(
                        [{"url": "http://img/a.png", "ocr_text": "old ocr"}],
                        ensure_ascii=False,
                    ),
                },
            )
        )
        session.add(
            RagbaseChunk(
                id=faq_id,
                tenant_id=1,
                knowledge_id="kn-1",
                knowledge_base_id=kb.id,
                content="q?",
                chunk_type="faq",
                content_revision=0,
            )
        )
        session.flush()
        svc = ChunkService(session)

        try:
            svc.UpdateChunk(faq_id, "nope")
            assert False, "faq must be rejected"
        except ValueError as exc:
            assert "image OCR" in str(exc)

        try:
            svc.UpdateChunk(parent_id, "   ")
            assert False, "empty must be rejected"
        except ValueError as exc:
            assert "cannot be empty" in str(exc)

        try:
            svc.UpdateChunk(
                parent_id,
                "see ![a](http://img/a.png) ![b](http://img/b.png)",
            )
            assert False, "new image must be rejected"
        except ValueError as exc:
            assert "adding images" in str(exc)

        edited_ocr = svc.UpdateChunk(ocr_id, "  new ocr text  ")
        assert edited_ocr.content == "new ocr text"
        assert edited_ocr.content_revision == 1
        ocr_row = session.get(RagbaseChunk, ocr_id)
        info = json.loads((ocr_row.metadata_json or {}).get("image_info") or "[]")
        assert info[0]["ocr_text"] == "new ocr text"

        stripped = svc.UpdateChunk(parent_id, "plain text without image")
        assert stripped.content_revision == 1
        child = session.get(RagbaseChunk, ocr_id)
        assert child.is_enabled is False
        session.commit()


