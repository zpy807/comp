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
from retrieve.service import RetrieveService


def test_knowledge_base_full_flow(tmp_path: Path):
    db = tmp_path / "t.db"
    SessionLocal = make_session_factory(f"sqlite:///{db.as_posix()}")
    sample = ROOT / "docs" / "samples" / "army-military-region" / "ground-truth" / "expected-findings.md"

    with SessionLocal() as session:
        auth = AuthService(session)
        users = {u.username: u for u in auth.seed_defaults()}
        kb = KnowledgeService(session, LocalFileStore(tmp_path / "files"))
        row = kb.create_kb("t", "test", created_by="admin")
        doc = kb.import_document(row.id, sample, actor="admin")

        agent = AgentCore(session, kb)
        pending = agent.propose_action("parse_index", {"document_id": doc.id}, "reviewer")
        assert pending.status == "pending"
        # 未确认前不应有片段
        assert kb.list_chunks(row.id, doc.id) == []

        agent.confirm_action(pending.id, "approver")
        chunks = kb.list_chunks(row.id, doc.id)
        assert len(chunks) >= 1

        c0 = chunks[0]
        edit = agent.propose_action(
            "propose_chunk_edit",
            {"chunk_id": c0.id, "new_content": "改写后的片段", "note": "t"},
            "reviewer",
        )
        agent.confirm_action(edit.id, "approver")
        assert kb.get_chunk(c0.id).content == "改写后的片段"
        assert "改写" in kb.chunk_diff(c0.id, 1, 2)

        hits = RetrieveService(session).search("改写", kb_id=row.id)
        assert hits and hits[0]["citation"]["chunk_id"] == c0.id

        try:
            auth.require(users["submitter"], "agent:confirm")
            assert False, "submitter should lack confirm"
        except PermissionError:
            pass

        session.commit()
