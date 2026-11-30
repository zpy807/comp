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


def test_blocks_2_to_5_pipeline(tmp_path: Path):
    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'b.db').as_posix()}")
    sample = ROOT / "docs" / "samples" / "army-military-region" / "ground-truth" / "expected-findings.md"

    with SessionLocal() as session:
        auth = AuthService(session)
        users = {u.username: u for u in auth.seed_defaults()}
        kb = KnowledgeService(session, LocalFileStore(tmp_path / "files"))
        agent = AgentCore(session, kb)

        # 块2 建库+分区
        row = kb.create_kb("web-demo", "网页演示库", kb_type="document", created_by="admin")
        folder = kb.add_folder(row.id, "入库区")
        assert folder.name == "入库区"

        # 块3 上传字节 + 提出解析（不直接生效）
        data = sample.read_bytes()
        doc = kb.import_bytes(row.id, "expected-findings.md", data, actor="reviewer")
        assert doc.status == "uploaded"
        pending = agent.propose_action("parse_index", {"document_id": doc.id}, "reviewer")
        assert kb.list_chunks(row.id, doc.id) == []

        # 块5 确认
        agent.confirm_action(pending.id, "approver")
        chunks = kb.list_chunks(row.id, doc.id)
        assert chunks

        # 块4 检索引用
        hits = RetrieveService(session).search("遗漏", kb_id=row.id, limit=5)
        assert hits and hits[0]["citation"]["chunk_id"]

        # submitter 不能确认
        try:
            auth.require(users["submitter"], "agent:confirm")
            assert False
        except PermissionError:
            pass

        assert agent.list_actions(status="confirmed")
        session.commit()
