"""对照 buildSearchTargets：文档标签 → ListKnowledgeIDsByTagIDs。"""

from __future__ import annotations

from pathlib import Path

from ragbase.services.search_targets import build_search_targets_for_session
from ragbase.services.util import new_id
from ragbase.store.db import (
    RagbaseKnowledge,
    RagbaseKnowledgeBase,
    RagbaseKnowledgeTag,
    RagbaseKnowledgeTagRelation,
    make_ragbase_session_factory,
)
from ragbase.types.caller_context import Caller, use_caller
from ragbase.types.search_scope import SEARCH_TARGET_KNOWLEDGE
from ragbase.types.tenant_roles import TENANT_ROLE_OWNER


def test_session_tag_scope_resolves_knowledge_ids(tmp_path: Path):
    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'tag.db').as_posix()}")
    kb_id = new_id()
    kid = new_id()
    tag_id = new_id()
    with SessionLocal() as session:
        session.add(
            RagbaseKnowledgeBase(id=kb_id, name="kb", type="document", tenant_id=1)
        )
        session.add(
            RagbaseKnowledge(
                id=kid,
                knowledge_base_id=kb_id,
                title="doc",
                file_name="a.md",
                source="local",
                channel="web",
                tenant_id=1,
            )
        )
        session.add(
            RagbaseKnowledgeTag(
                id=tag_id,
                seq_id=1,
                tenant_id=1,
                knowledge_base_id=kb_id,
                name="重要",
            )
        )
        session.add(RagbaseKnowledgeTagRelation(knowledge_id=kid, tag_id=tag_id))
        session.commit()

        with use_caller(Caller(tenant_id=1, user_id="u1", role=TENANT_ROLE_OWNER)):
            targets = build_search_targets_for_session(
                session,
                knowledge_base_ids=[kb_id],
                tag_scopes=[{"knowledge_base_id": kb_id, "tag_ids": [tag_id]}],
                retrieval_tenant_id=1,
            )
        assert len(targets) == 1
        assert targets[0].type == SEARCH_TARGET_KNOWLEDGE
        assert targets[0].knowledge_ids == [kid]
        assert targets[0].scope_tag_ids == [tag_id]
