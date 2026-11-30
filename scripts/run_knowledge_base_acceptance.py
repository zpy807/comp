#!/usr/bin/env python3
"""阶段1验收：知识库全套 + 权限 + 检索引用 + 确认门闩。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from agent_core.service import AgentCore
from auth.service import AuthService
from common.adapters import LocalFileStore
from common.models import make_session_factory
from knowledge.service import KnowledgeService
from org.service import OrgService
from retrieve.service import RetrieveService

SAMPLE = ROOT / "docs" / "samples" / "army-military-region"
DATA = ROOT / "data"


def main() -> int:
    DATA.mkdir(exist_ok=True)
    db = DATA / "knowledge_platform.db"
    if db.exists():
        db.unlink()
    SessionLocal = make_session_factory(f"sqlite:///{db.as_posix()}")

    with SessionLocal() as session:
        auth = AuthService(session)
        users = {u.username: u for u in auth.seed_defaults()}
        submitter = users["submitter"]
        admin = users["admin"]
        approver = users["approver"]

        org = OrgService(session)
        scene = org.ensure_scene("army-military-region", "示例·某陆军军区", False)
        org.import_directory_csv(scene, SAMPLE / "org" / "organization-directory.csv")

        kb_svc = KnowledgeService(session, LocalFileStore(DATA / "files"))
        kb = kb_svc.create_kb(
            "army-history",
            "陆军样例定稿库",
            scene_id=scene.id,
            kb_type="case",
            created_by=admin.username,
        )
        kb_svc.add_folder(kb.id, "ground-truth")
        doc = kb_svc.import_document(
            kb.id,
            SAMPLE / "ground-truth" / "all-duties.csv",
            title="全部职责金标",
            tags=["sample"],
            actor=admin.username,
        )

        agent = AgentCore(session, kb_svc)
        # 写操作须确认：报送人不能确认
        pending = agent.propose_action(
            "parse_index", {"document_id": doc.id}, proposed_by=submitter.username
        )
        denied = False
        try:
            auth.require(submitter, "agent:confirm")
        except PermissionError:
            denied = True
        action = agent.confirm_action(pending.id, confirmed_by=approver.username)

        chunks = kb_svc.list_chunks(kb.id, doc.id)
        assert chunks, "expected chunks after process"

        # 直接编辑会产生版本；经确认门闩改片段
        first = chunks[0]
        edit = agent.propose_action(
            "propose_chunk_edit",
            {
                "chunk_id": first.id,
                "new_content": first.content + "\n（口径修订）",
                "note": "acceptance",
            },
            proposed_by=approver.username,
        )
        agent.confirm_action(edit.id, confirmed_by=approver.username)
        updated = kb_svc.get_chunk(first.id)
        assert updated.version >= 2
        diff = kb_svc.chunk_diff(first.id, 1, updated.version)
        assert diff

        rolled = agent.propose_action(
            "chunk_rollback",
            {"chunk_id": first.id, "to_version": 1},
            proposed_by=approver.username,
        )
        agent.confirm_action(rolled.id, confirmed_by=approver.username)

        hits = RetrieveService(session).search(
            "年度军事训练计划", kb_id=kb.id, limit=5
        )
        assert hits, "expected retrieval hits"
        assert "citation" in hits[0]
        assert hits[0]["citation"]["chunk_id"]

        # submitter 无 admin 权限
        no_admin = False
        try:
            auth.require(submitter, "kb:admin")
        except PermissionError:
            no_admin = True

        key = auth.create_api_key(admin.id, "accept", ["kb:read", "audit:read"])
        events = auth.list_audit(20)
        session.commit()

        summary = {
            "pass_knowledge_base_phase1": True,
            "kb_id": kb.id,
            "document_id": doc.id,
            "process_action": action.result,
            "chunk_count": len(chunks),
            "chunk_version_after_edit": updated.version,
            "diff_preview": diff.splitlines()[:8],
            "retrieval_top": hits[0]["citation"],
            "submitter_denied_confirm": denied,
            "submitter_denied_kb_admin": no_admin,
            "api_key_prefix": key.token[:8],
            "audit_count": len(events),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
