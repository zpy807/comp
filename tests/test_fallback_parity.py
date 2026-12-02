"""对照官方 handleFallbackResponse / buildFallbackMessages。"""

from __future__ import annotations

from weknora.agent.events import EventBus
from weknora.chat_pipeline.fallback import (
    build_fallback_messages,
    handle_fallback_response,
    handle_fixed_fallback,
    handle_model_fallback,
    render_fallback_prompt,
)
from weknora.chat_pipeline.types import ChatManage


def test_fixed_fallback_emits_is_fallback():
    bus = EventBus(request_id="r1")
    chat = ChatManage(
        query="q",
        knowledge_base_ids=["kb"],
        fallback_strategy="fixed",
        fallback_response="库里没有相关内容",
        event_bus=bus,
    )
    text = handle_fixed_fallback(chat)
    assert text == "库里没有相关内容"
    assert chat.is_fallback is True
    assert chat.chat_response == text
    done = [e for e in bus.events if e.get("response_type") == "answer" and e.get("done")]
    assert len(done) == 1
    assert done[0].get("is_fallback") is True or done[0]["data"].get("is_fallback") is True


def test_model_without_prompt_or_bus_falls_to_fixed():
    chat = ChatManage(
        query="q",
        knowledge_base_ids=[],
        fallback_strategy="model",
        fallback_prompt="",
        fallback_response="fixed-text",
    )
    assert handle_model_fallback(None, chat) == "fixed-text"
    assert chat.is_fallback is True

    chat2 = ChatManage(
        query="q",
        knowledge_base_ids=[],
        fallback_strategy="model",
        fallback_prompt="Answer {{query}}",
        fallback_response="fixed-text",
        event_bus=None,
    )
    assert handle_model_fallback(None, chat2) == "fixed-text"


def test_build_fallback_messages_includes_history():
    chat = ChatManage(
        query="现在还能继续讲吗？",
        knowledge_base_ids=[],
        history=[
            {"query": "先介绍一下 WeKnora", "answer": "WeKnora 是一个知识库问答系统。"}
        ],
        language="zh-CN",
    )
    messages = build_fallback_messages(
        chat, "Answer the latest user question: 现在还能继续讲吗？"
    )
    assert len(messages) == 4
    assert messages[0]["role"] == "system"
    assert "Answer the latest user question" in messages[0]["content"]
    assert "Source data boundary" in messages[0]["content"]
    assert messages[1]["role"] == "user"
    assert messages[1]["content"] == "先介绍一下 WeKnora"
    assert messages[2]["role"] == "assistant"
    assert messages[2]["content"] == "WeKnora 是一个知识库问答系统。"
    assert messages[3]["role"] == "user"
    assert "现在还能继续讲吗？" in messages[3]["content"]


def test_render_fallback_prompt_placeholders():
    chat = ChatManage(
        query="原始",
        rewrite_query="改写后的问题",
        knowledge_base_ids=[],
        fallback_prompt="Q={{query}} L={{language}} D={{kb_documents}}",
        language="zh-CN",
    )
    got = render_fallback_prompt(None, chat)
    assert "改写后的问题" in got
    assert "zh-CN" in got


def test_handle_fallback_strategy_dispatch(monkeypatch):
    chat = ChatManage(
        query="q",
        knowledge_base_ids=[],
        fallback_strategy="fixed",
        fallback_response="ok",
        event_bus=EventBus(),
    )
    assert handle_fallback_response(None, chat) == "ok"

    calls = {"n": 0}

    def _model(session, c):
        calls["n"] += 1
        return "model-ans"

    monkeypatch.setattr(
        "weknora.chat_pipeline.fallback.handle_model_fallback", _model
    )
    chat2 = ChatManage(
        query="q",
        knowledge_base_ids=[],
        fallback_strategy="model",
        fallback_prompt="x",
        event_bus=EventBus(),
    )
    assert handle_fallback_response(None, chat2) == "model-ans"
    assert calls["n"] == 1


def test_model_fallback_uses_history_shaped_messages(monkeypatch):
    captured: dict = {}

    class _Model:
        def chat(self, messages, **_k):
            captured["messages"] = messages
            return {"choices": [{"message": {"content": "兜底回答"}}]}

    monkeypatch.setattr(
        "weknora.models.runtime.get_chat",
        lambda *_a, **_k: _Model(),
    )
    bus = EventBus()
    chat = ChatManage(
        query="现在还能继续讲吗？",
        knowledge_base_ids=[],
        chat_model_id="local-summary",
        fallback_strategy="model",
        fallback_prompt="Answer the latest user question: {{query}}",
        history=[
            {"query": "先介绍一下 WeKnora", "answer": "WeKnora 是一个知识库问答系统。"}
        ],
        event_bus=bus,
    )
    text = handle_model_fallback(None, chat)
    assert text == "兜底回答"
    assert chat.is_fallback is True
    msgs = captured["messages"]
    assert len(msgs) == 4
    assert msgs[0]["role"] == "system"
    assert msgs[3]["content"] == "现在还能继续讲吗？"
