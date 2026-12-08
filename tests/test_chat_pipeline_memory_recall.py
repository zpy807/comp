"""对照官方 MEMORY_RECALL：注入 memory_prompt + SSE memory_recalled。"""

from __future__ import annotations

from ragbase.agent.events import EventBus
from ragbase.chat_pipeline.into_chat import PluginIntoChatMessage, prepare_chat_messages
from ragbase.chat_pipeline.memory_recall import PluginMemoryRecall, emit_memory_recalled
from ragbase.chat_pipeline.types import ChatManage, EventType


class _StubMemory:
    def __init__(self, recall: dict | None = None):
        self.recall = recall or {"prompt": "", "items": [], "used": []}
        self.last_query = ""
        self.calls = 0

    def Recall(self, query: str, **_k):
        self.calls += 1
        self.last_query = query
        return self.recall


def test_memory_recall_skips_without_service():
    chat = ChatManage(query="你好", knowledge_base_ids=[])
    PluginMemoryRecall().on_event("memory_recall", chat, lambda: None, session=None)
    assert chat.memory_prompt == ""
    assert chat.used_memories == []


def test_memory_reaches_the_messages_sent_to_the_model():
    stub = _StubMemory(
        {
            "prompt": "\n<user_memory>\nPreferences:\n- 回答请直接给结论\n</user_memory>\n",
            "items": [{"id": "m1", "kind": "preference", "content": "回答请直接给结论"}],
            "used": [{"id": "m1", "kind": "preference", "content": "回答请直接给结论"}],
        }
    )
    chat = ChatManage(
        query="帮我看看这个报错",
        user_content="帮我看看这个报错",
        knowledge_base_ids=[],
        system_prompt="你是一个助手。",
    )
    next_called = {"v": False}

    def _next():
        next_called["v"] = True
        return None

    err = PluginMemoryRecall(stub).on_event("memory_recall", chat, _next, session=None)
    assert err is None
    assert next_called["v"] is True
    assert stub.last_query == "帮我看看这个报错"

    messages = prepare_chat_messages(chat)
    assert messages[0]["role"] == "system"
    assert "回答请直接给结论" in messages[0]["content"]
    assert "<user_memory>" in messages[0]["content"]
    assert messages[0]["content"].startswith("你是一个助手。")


def test_memory_absent_when_nothing_recalled():
    chat = ChatManage(
        query="随便问点什么",
        knowledge_base_ids=[],
        system_prompt="你是一个助手。",
    )
    PluginMemoryRecall(_StubMemory()).on_event("memory_recall", chat, lambda: None)
    assert chat.memory_prompt == ""
    assert chat.used_memories == []
    messages = prepare_chat_messages(chat)
    assert "<user_memory>" not in messages[0]["content"]


def test_memory_recall_emits_what_the_answer_saw():
    used = [{"id": "m1", "kind": "profile", "content": "在做医疗影像"}]
    stub = _StubMemory(
        {
            "prompt": "\n<user_memory>\nAbout the user:\n- 在做医疗影像\n</user_memory>\n",
            "items": [{"id": "m1", "kind": "profile", "content": "在做医疗影像"}],
            "used": used,
        }
    )
    bus = EventBus(request_id="req-1", assistant_message_id="a1")
    received: list = []
    bus.subscribe(
        lambda payload: received.append(payload)
        if payload.get("response_type") == "memory_recalled"
        else None
    )
    chat = ChatManage(query="继续上次的事", knowledge_base_ids=[], event_bus=bus)
    PluginMemoryRecall(stub).on_event("memory_recall", chat, lambda: None)

    assert len(received) == 1
    assert received[0]["data"]["memories"] == used
    assert chat.used_memories == used


def test_emit_memory_recalled_best_effort_empty_or_no_bus():
    chat = ChatManage(query="q", knowledge_base_ids=[])
    emit_memory_recalled(chat, [{"id": "m1"}])  # 无 bus 不炸
    bus = EventBus()
    chat.event_bus = bus
    emit_memory_recalled(chat, [])
    assert bus.events == []


def test_memory_prompt_injected_into_system_via_session(monkeypatch):
    chat = ChatManage(
        query="q",
        knowledge_base_ids=["kb"],
        system_prompt="系统提示",
        memory_prompt="",
        merge_result=[{"id": "1", "content": "资料A", "knowledge_title": "d"}],
    )

    class _Sess:
        pass

    class _Mem:
        def __init__(self, *_a, **_k):
            pass

        def Recall(self, query: str, **_k):
            assert query == "q"
            return {
                "prompt": "<user_memory>用户喜欢简洁回答</user_memory>",
                "used": [{"id": "m1", "kind": "preference", "content": "用户喜欢简洁回答"}],
                "items": [{"id": "m1", "kind": "preference", "content": "用户喜欢简洁回答"}],
            }

    monkeypatch.setattr("ragbase.services.memory.MemoryService", _Mem)
    bus = EventBus()
    chat.event_bus = bus
    PluginMemoryRecall().on_event("memory_recall", chat, lambda: None, session=_Sess())
    assert "用户喜欢简洁回答" in chat.memory_prompt
    assert any(e.get("response_type") == "memory_recalled" for e in bus.events)

    PluginIntoChatMessage().on_event("into_chat_message", chat, lambda: None)
    sys = chat.chat_messages[0]["content"]
    assert "系统提示" in sys
    assert "用户喜欢简洁回答" in sys


def test_memory_recall_stage_is_registered():
    assert PluginMemoryRecall().activation_events() == [EventType.MEMORY_RECALL]
