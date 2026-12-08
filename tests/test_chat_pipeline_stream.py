"""对照 CHAT_COMPLETION_STREAM：真 token 流式 + references 在 answer 前。"""

from __future__ import annotations

import json
from typing import Any, Iterator

from ragbase.chat_pipeline.completion import (
    EMPTY_TRUNCATED_ANSWER_FALLBACK,
    PluginChatCompletion,
    is_length_finish_reason,
)
from ragbase.chat_pipeline.manager import EventManager
from ragbase.chat_pipeline.runner import assemble_pipeline, run_knowledge_qa_pipeline
from ragbase.chat_pipeline.types import ChatManage, EventType
from ragbase.agent.types import CustomAgentConfig
from ragbase.models.runtime.chat import ChatClient
from ragbase.models.runtime.config import RuntimeConfig


def test_is_length_finish_reason():
    assert is_length_finish_reason("length")
    assert is_length_finish_reason("max_tokens")
    assert not is_length_finish_reason("stop")


def test_local_chat_stream_yields_chunks():
    client = ChatClient(
        RuntimeConfig(
            model_id="local-summary",
            model_name="local-summary",
            model_type="KnowledgeQA",
            source="local",
        )
    )
    parts = list(
        client.chat_stream([{"role": "user", "content": "hello world from stream"}])
    )
    assert any(p.get("content") for p in parts)
    assert parts[-1].get("done") is True
    full = "".join(str(p.get("content") or "") for p in parts)
    assert "hello world" in full


def test_plugin_stream_emits_via_token_sink():
    mgr = EventManager()
    mgr.register(PluginChatCompletion())
    seen: list[tuple[str, bool]] = []

    def sink(delta: str, *, done: bool = False) -> None:
        seen.append((delta, done))

    chat = ChatManage(
        query="流式测试问题",
        user_content="流式测试问题",
        chat_model_id="local-summary",
        token_sink=sink,
    )
    err = mgr.trigger(EventType.CHAT_COMPLETION_STREAM, chat, session=None)
    assert err is None
    assert chat.chat_response
    assert any(d for d, _ in seen if d)
    assert seen[-1] == ("", True)


def test_plugin_truncated_empty_fallback():
    class _FakeModel:
        def chat_stream(self, messages, **kwargs):  # noqa: ANN001
            _ = messages, kwargs
            yield {"content": "", "done": False, "finish_reason": ""}
            yield {"content": "", "done": True, "finish_reason": "length"}

    # 直接测逻辑：注入假模型
    chat = ChatManage(
        query="q",
        user_content="q",
        chat_model_id="local-summary",
        token_sink=lambda *a, **k: None,
    )
    from ragbase.chat_pipeline import completion as comp_mod

    orig = comp_mod._resolve_chat_model
    comp_mod._resolve_chat_model = lambda session, chat: _FakeModel()  # type: ignore
    try:
        mgr = EventManager()
        mgr.register(PluginChatCompletion())
        err = mgr.trigger(EventType.CHAT_COMPLETION_STREAM, chat, session=None)
        assert err is None
        assert chat.chat_response == EMPTY_TRUNCATED_ANSWER_FALLBACK
    finally:
        comp_mod._resolve_chat_model = orig


def test_pipeline_sse_order_refs_before_answer():
    # 无知识库：纯聊天流式
    cfg = CustomAgentConfig(agent_mode="quick-answer", multi_turn_enabled=True)
    lines = list(
        run_knowledge_qa_pipeline(
            session=None,
            retrieve=None,
            config=cfg,
            query="你好啊流式",
            knowledge_base_ids=[],
        )
    )
    types: list[str] = []
    for line in lines:
        assert line.startswith("data: ")
        payload = json.loads(line[len("data: ") :].strip())
        types.append(payload.get("response_type") or "")
    assert "agent_query" in types
    assert "answer" in types
    assert "complete" in types
    # 无 KB 时无 references；answer 必须在 complete 前
    assert types.index("answer") < types.index("complete")
    # 至少有一段非空 answer
    answers = []
    for line in lines:
        payload = json.loads(line[len("data: ") :].strip())
        if payload.get("response_type") == "answer" and payload.get("content"):
            answers.append(payload["content"])
    assert answers
    assert "你好啊流式" in "".join(answers)


def test_assemble_keeps_stream_last():
    chat = ChatManage(knowledge_base_ids=["kb"], query="q")
    stages = assemble_pipeline(chat)
    assert stages[-1] == EventType.CHAT_COMPLETION_STREAM
