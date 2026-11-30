"""加厚块 A–E：产品级知识库 / 流水线 / 混合检索问答 / Agent / 权限。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from agent_core.service import AgentCore
from auth.service import AuthService
from common.adapters import LocalFileStore
from common.models import make_session_factory
from knowledge.service import KnowledgeService
from pipeline.service import ParsePipeline
from rag.service import RagService
from retrieve.service import RetrieveService


def test_block_a_kb_status_chunks_versions(tmp_path: Path):
    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'a.db').as_posix()}")
    sample = ROOT / "docs" / "samples" / "army-military-region" / "ground-truth" / "expected-findings.md"
    with SessionLocal() as session:
        kb = KnowledgeService(session, LocalFileStore(tmp_path / "files"))
        AuthService(session).seed_defaults()
        row = kb.create_kb("thick-a", "加厚库A", kb_type="document", created_by="admin")
        folder = kb.add_folder(row.id, "规章")
        doc = kb.import_bytes(row.id, "expected-findings.md", sample.read_bytes(), folder_id=folder.id, actor="reviewer")
        assert doc.status == "uploaded"
        job = kb.process_document(doc.id, actor="approver")
        assert job.status == "done"
        assert kb.get_document(doc.id).status == "indexed"
        chunks = kb.list_chunks(row.id, doc.id)
        assert chunks
        ch = chunks[0]
        kb.apply_chunk_edit(ch.id, ch.content + "\n补充", editor="approver", note="edit")
        versions = kb.list_chunk_versions(ch.id)
        assert len(versions) >= 2
        diff = kb.chunk_diff(ch.id, 1, 2)
        assert "补充" in diff or "+++" in diff
        summary = kb.document_summary(row.id)
        assert summary["by_status"].get("indexed", 0) >= 1
        session.commit()


def test_block_b_pipeline_stages(tmp_path: Path):
    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'b.db').as_posix()}")
    with SessionLocal() as session:
        store = LocalFileStore(tmp_path / "files")
        kb = KnowledgeService(session, store)
        pipe = ParsePipeline(session, store)
        row = kb.create_kb("thick-b", "流水线库")
        doc = kb.import_bytes(row.id, "note.md", b"# hello\n\nworld duty plan", actor="admin")
        job = pipe.enqueue(doc.id, actor="admin")
        assert job.status == "queued"
        job = pipe.run_job(job.id, actor="admin")
        assert job.status == "done"
        assert job.stage == "done"
        assert job.progress == 100
        assert kb.list_chunks(row.id, doc.id)
        jobs = pipe.list_jobs(kb_id=row.id)
        assert jobs and jobs[0].id == job.id
        session.commit()


def test_block_c_hybrid_retrieve_and_rag(tmp_path: Path):
    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'c.db').as_posix()}")
    with SessionLocal() as session:
        kb = KnowledgeService(session, LocalFileStore(tmp_path / "files"))
        row = kb.create_kb("thick-c", "检索库")
        doc = kb.import_bytes(
            row.id,
            "duties.md",
            "年度军事训练计划由作训部门牵头。\n遗漏事项需要补报。".encode("utf-8"),
            actor="admin",
        )
        kb.process_document(doc.id, actor="admin")
        hits = RetrieveService(session).search("军事训练", kb_id=row.id, limit=3)
        assert hits and hits[0]["citation"]["chunk_id"]
        rag = RagService(session).answer("军事训练谁牵头？", kb_id=row.id, actor="admin")
        assert rag["mode"] == "extractive"
        assert rag["citations"]
        assert "训练" in rag["answer"] or "牵头" in rag["answer"] or "检索" in rag["answer"]
        session.commit()


def test_block_d_agent_tools_and_hitl(tmp_path: Path):
    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'd.db').as_posix()}")
    with SessionLocal() as session:
        auth = AuthService(session)
        users = {u.username: u for u in auth.seed_defaults()}
        kb = KnowledgeService(session, LocalFileStore(tmp_path / "files"))
        agent = AgentCore(session, kb)
        row = kb.create_kb("thick-d", "Agent库")
        doc = kb.import_bytes(
            row.id, "x.md", "# x\n\n职责交叉检查".encode("utf-8"), actor="reviewer"
        )
        tools = agent.list_tools()
        names = {t["name"] for t in tools}
        assert {"kb_search", "list_docs", "read_chunk", "propose_parse"} <= names

        pending = agent.propose_action("parse_index", {"document_id": doc.id}, "reviewer")
        auth.require(users["approver"], "agent:confirm")
        agent.confirm_action(pending.id, "approver")
        assert kb.list_chunks(row.id, doc.id)

        out = agent.chat_turn("职责交叉", kb_id=row.id, actor="reviewer")
        assert out["reply"] and out["tool_calls"]
        try:
            auth.require(users["submitter"], "agent:confirm")
            assert False
        except PermissionError:
            pass
        session.commit()


def test_block_e_workspace_bindings_audit_filter(tmp_path: Path):
    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'e.db').as_posix()}")
    with SessionLocal() as session:
        from common.models import OrgScene

        auth = AuthService(session)
        users = {u.username: u for u in auth.seed_defaults()}
        scene = OrgScene(code="army", name="陆军场景", framework_mounted=False)
        session.add(scene)
        session.flush()
        kb = KnowledgeService(session, LocalFileStore(tmp_path / "files"))
        row = kb.create_kb("thick-e", "权限库", scene_id=scene.id, created_by="admin")
        auth.bind_resource(users["reviewer"].id, "knowledge_base", str(row.id), "editor")
        assert auth.can_access_kb(users["reviewer"], row.id, write=True)
        bindings = auth.list_bindings(resource_type="knowledge_base")
        assert any(b.resource_id == str(row.id) for b in bindings)
        key = auth.create_api_key(users["admin"].id, "e-key", ["kb:read", "audit:read"])
        assert key.token
        events = auth.list_audit(20, action="api_key_create")
        assert events
        visible = auth.list_visible_kb_ids(users["reviewer"])
        assert visible is None or row.id in visible
        session.commit()
