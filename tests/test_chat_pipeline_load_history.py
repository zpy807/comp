"""对照官方 LOAD_HISTORY。"""

from __future__ import annotations

from pathlib import Path

from weknora.chat_pipeline.load_history import (
    PluginLoadHistory,
    load_and_process_history,
)
from weknora.chat_pipeline.runner import assemble_pipeline, chat_manage_from_agent
from weknora.chat_pipeline.types import ChatManage, EventType
from weknora.agent.types import CustomAgentConfig
from weknora.services.session import SessionService
from weknora.store.db import make_weknora_session_factory
from weknora.services.util import new_id


def test_load_and_process_history_pairs_and_limits():
    msgs = [
        {"request_id": "r1", "role": "user", "content": "q1", "created_at": "2020-01-01T00:00:00"},
        {"request_id": "r1", "role": "assistant", "content": "a1", "created_at": "2020-01-01T00:00:01"},
        {"request_id": "r2", "role": "user", "content": "q2", "created_at": "2020-01-02T00:00:00"},
        {
            "request_id": "r2",
            "role": "assistant",
            "content": "<think>x</think>a2",
            "created_at": "2020-01-02T00:00:01",
        },
        {"request_id": "r3", "role": "user", "content": "q3", "created_at": "2020-01-03T00:00:00"},
        {"request_id": "r3", "role": "assistant", "content": "a3", "created_at": "2020-01-03T00:00:01"},
    ]
    got = load_and_process_history(msgs, max_rounds=2)
    assert len(got) == 2
    assert got[0]["query"] == "q2"
    assert got[0]["answer"] == "a2"  # think 标签已剥
    assert got[1]["query"] == "q3"


def test_load_history_appends_captions_and_upload_only():
    msgs = [
        {
            "request_id": "r1",
            "role": "user",
            "content": "",
            "created_at": "2020-01-01T00:00:00",
            "images": [{"caption": "一张发票"}],
            "attachments": [
                {"file_name": "a.txt", "file_type": "text/plain", "content": "hello"}
            ],
        },
        {
            "request_id": "r1",
            "role": "assistant",
            "content": "ok",
            "created_at": "2020-01-01T00:00:01",
        },
    ]
    got = load_and_process_history(msgs, max_rounds=5, language="zh-CN")
    assert len(got) == 1
    assert "请根据我上传的内容回答" in got[0]["query"]
    assert "[用户上传图片内容]" in got[0]["query"]
    assert "一张发票" in got[0]["query"]
    assert "<attachments>" in got[0]["query"]


def test_plugin_skips_when_max_rounds_zero():
    chat = ChatManage(query="hi", max_rounds=0, session_id="s1")
    PluginLoadHistory().on_event("load_history", chat, lambda: None, session=None)
    assert chat.history_loaded is True
    assert chat.history == []


def test_plugin_loads_from_session_db(tmp_path: Path):
    SessionLocal = make_weknora_session_factory(f"sqlite:///{(tmp_path / 'h.db').as_posix()}")
    sid = new_id()
    with SessionLocal() as session:
        svc = SessionService(session)
        svc.Ensure(sid)
        rid = new_id()
        svc.AppendMessage(
            sid,
            {
                "id": new_id(),
                "role": "user",
                "content": "上一问",
                "request_id": rid,
                "is_completed": True,
            },
        )
        svc.AppendMessage(
            sid,
            {
                "id": new_id(),
                "role": "assistant",
                "content": "上一答",
                "request_id": rid,
                "is_completed": True,
                "knowledge_references": [{"id": "c1"}],
            },
        )
        session.commit()

        chat = ChatManage(query="新问题", max_rounds=5, session_id=sid)
        err = PluginLoadHistory().on_event(
            "load_history", chat, lambda: None, session=session
        )
        assert err is None
        assert chat.history_loaded
        assert len(chat.history) == 1
        assert chat.history[0]["query"] == "上一问"
        assert chat.history[0]["answer"] == "上一答"
        assert chat.history[0]["knowledge_references"]


def test_assemble_includes_load_history_when_rounds():
    chat = chat_manage_from_agent(
        query="q",
        config=CustomAgentConfig.from_dict(
            {"model_id": "local-summary", "multi_turn_enabled": True, "history_turns": 5}
        ),
        knowledge_base_ids=["kb1"],
    )
    stages = assemble_pipeline(chat)
    assert stages[0] == EventType.LOAD_HISTORY
    assert stages[1] == EventType.MEMORY_RECALL
    assert stages[2] == EventType.QUERY_UNDERSTAND
    assert EventType.CHUNK_SEARCH_PARALLEL in stages

    pure = chat_manage_from_agent(
        query="hi",
        config=CustomAgentConfig.from_dict(
            {"model_id": "local-summary", "multi_turn_enabled": False}
        ),
        knowledge_base_ids=[],
    )
    assert assemble_pipeline(pure) == [
        EventType.MEMORY_RECALL,
        EventType.CHAT_COMPLETION_STREAM,
    ]
