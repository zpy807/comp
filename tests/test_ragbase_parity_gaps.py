"""KnowledgeQA / query_understand / web_fetch / search_targets parity 补齐。"""

from __future__ import annotations

from pathlib import Path

import pytest

from ragbase.agent.types import CustomAgentConfig
from ragbase.chat_pipeline.query_understand import (
    PluginQueryUnderstand,
    build_understand_prompts,
    format_conversation_history,
    _apply_intent_prompt_override,
)
from ragbase.chat_pipeline.types import ChatManage, INTENT_GREETING
from ragbase.chat_pipeline.web_fetch import PluginWebFetch, _result_fetch_url
from ragbase.services.session_qa_helpers import restrict_tag_scopes_to_agent_scope
from ragbase.services.session_turn import hold_session_turn, session_has_incomplete_assistant
from ragbase.services.session_busy_gate import ErrRewindSourceBusy
from ragbase.services.search_targets import build_search_targets_for_session
from ragbase.services.util import new_id
from ragbase.store.db import RagbaseMessage, make_ragbase_session_factory
from ragbase.types.message_attachment import MessageAttachment


def test_format_conversation_history_official_blocks():
    text = format_conversation_history(
        [{"query": "Q1", "answer": "A1"}, {"query": "Q2", "answer": "A2"}]
    )
    assert "------BEGIN------" in text
    assert "User question: Q1" in text
    assert "Assistant answer: A1" in text
    assert "------END------" in text
    assert format_conversation_history([]) == ""


def test_build_understand_prompts_includes_attachments():
    chat = ChatManage(
        query="总结附件",
        attachments=[
            MessageAttachment(id="d1", file_name="report.pdf", content="PDF 正文")
        ],
    )
    _sys, user = build_understand_prompts(chat)
    assert "report.pdf" in user
    assert "<no_document_attached />" not in user
    chat2 = ChatManage(query="无附件")
    _, user2 = build_understand_prompts(chat2)
    assert "<no_document_attached />" in user2


def test_intent_prompt_agent_over_global():
    chat = ChatManage(intent=INTENT_GREETING, intent_prompts={INTENT_GREETING: "agent hi"})
    assert _apply_intent_prompt_override(chat, {INTENT_GREETING: "global hi"})
    assert chat.system_prompt_override == "agent hi"


def test_intent_prompt_falls_back_to_global():
    chat = ChatManage(intent=INTENT_GREETING)
    assert _apply_intent_prompt_override(chat, {INTENT_GREETING: "global hi"})
    assert chat.system_prompt_override == "global hi"


def test_restrict_tag_scopes_to_agent_scope():
    agent = CustomAgentConfig.from_dict(
        {"kb_selection_mode": "selected", "knowledge_bases": ["kb-ok"]}
    )
    scopes = [
        {"knowledge_base_id": "kb-ok", "tag_ids": ["t1"]},
        {"knowledge_base_id": "kb-bad", "tag_ids": ["t2"]},
    ]
    out = restrict_tag_scopes_to_agent_scope(
        agent,
        session_tenant_id=2,
        agent_tenant_id=1,
        tag_scopes=scopes,
    )
    assert len(out) == 1
    assert out[0]["knowledge_base_id"] == "kb-ok"


def test_tag_scope_resolution_failure_raises():
    class _KnSvc:
        def __init__(self, session):
            pass

        def ListKnowledgeIDsByTagIDs(self, *args, **kwargs):
            raise RuntimeError("db down")

        def GetKnowledgeBatchWithSharedAccess(self, *args, **kwargs):
            return []

    class _KbSvc:
        def __init__(self, session):
            pass

        def GetKnowledgeBasesByIDsOnly(self, ids):
            class _Row:
                id = "kb1"
                type = "document"
                tenant_id = 1

            return [_Row()]

    class _Perm:
        def Check(self, *args, **kwargs):
            return True, None

    session = object()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("ragbase.services.search_targets.KnowledgeService", _KnSvc)
        mp.setattr("ragbase.services.search_targets.KnowledgeBaseService", _KbSvc)
        mp.setattr("ragbase.services.search_targets.KBShareService", lambda s: object())
        mp.setattr("ragbase.access.kb_read_permissions", lambda shares: _Perm())
        with pytest.raises(RuntimeError, match="resolve knowledge IDs"):
            build_search_targets_for_session(
                session,
                knowledge_base_ids=["kb1"],
                tag_scopes=[{"knowledge_base_id": "kb1", "tag_ids": ["tag1"]}],
            )


def test_web_fetch_url_precedence_and_ssrf_skip():
    assert _result_fetch_url({"link": "https://b.test", "id": "https://a.test"}) == "https://b.test"
    assert (
        _result_fetch_url({"id": "not-a-url", "url": "https://ok.example/"})
        == "https://ok.example/"
    )
    mgr_calls = {"n": 0}

    def bad_fetch(url: str) -> str:
        mgr_calls["n"] += 1
        raise ValueError("ssrf")

    chat = ChatManage(
        web_search_enabled=True,
        web_fetch_enabled=True,
        rerank_result=[
            {
                "id": "http://127.0.0.1/secret",
                "content": "snip",
                "knowledge_source": "web_search",
            }
        ],
    )
    PluginWebFetch(fetch_fn=bad_fetch).on_event("web_fetch", chat, lambda: None)
    assert chat.rerank_result[0]["content"] == "snip"
    assert mgr_calls["n"] == 1


def test_session_has_incomplete_assistant_and_hold_block(tmp_path: Path):
    SessionLocal = make_ragbase_session_factory(
        f"sqlite:///{(tmp_path / 'turn.db').as_posix()}"
    )
    sid = new_id()
    mid = new_id()
    with SessionLocal() as session:
        session.add(
            RagbaseMessage(
                id=mid,
                session_id=sid,
                tenant_id=1,
                role="assistant",
                content="...",
                is_completed=False,
            )
        )
        session.commit()
        assert session_has_incomplete_assistant(session, sid) is True
        _, err = hold_session_turn(
            sid, db_session=session, block_on_incomplete_assistant=True
        )
        assert isinstance(err, ErrRewindSourceBusy)


def test_persist_image_caption(tmp_path: Path):
    SessionLocal = make_ragbase_session_factory(
        f"sqlite:///{(tmp_path / 'cap.db').as_posix()}"
    )
    sid = new_id()
    uid = new_id()
    with SessionLocal() as session:
        session.add(
            RagbaseMessage(
                id=uid,
                session_id=sid,
                tenant_id=1,
                role="user",
                content="看图",
                meta={"images": [{"url": "https://x/a.png", "caption": ""}]},
            )
        )
        session.commit()
        import ragbase.chat_pipeline.query_understand as qu

        class _Fake:
            def chat(self, messages, **kwargs):
                _ = messages, kwargs
                return {
                    "choices": [
                        {
                            "message": {
                                "content": (
                                    '{"rewrite_query":"q",'
                                    '"intent":"kb_search",'
                                    '"image_description":"识别为铭牌"}'
                                )
                            }
                        }
                    ]
                }

        orig = qu.select_understand_model
        qu.select_understand_model = lambda session, chat, has_images: (_Fake(), True)
        try:
            chat = ChatManage(
                query="看图",
                session_id=sid,
                user_message_id=uid,
                enable_rewrite=True,
                images=[{"url": "https://x/a.png"}],
            )
            PluginQueryUnderstand().on_event(
                "query_understand", chat, lambda: None, session=session
            )
            from ragbase.services.session import SessionService

            msg = SessionService(session).GetMessage(sid, uid)
            assert (msg.get("meta") or {}).get("images")[0]["caption"] == "识别为铭牌"
        finally:
            qu.select_understand_model = orig