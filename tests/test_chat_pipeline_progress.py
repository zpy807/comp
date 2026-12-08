"""对照 progress.go：检索窗口开闭与文案。"""

from __future__ import annotations

from ragbase.agent.events import EventBus
from ragbase.chat_pipeline.errors import ErrSearchNothing
from ragbase.chat_pipeline.progress import (
    RETRIEVAL_PROGRESS_TOOL,
    begin_retrieval_progress,
    end_retrieval_progress,
    is_consolidated_retrieval_stage,
    last_consolidated_retrieval_stage,
    should_close_retrieval_progress,
    should_emit_query_understand_progress,
)
from ragbase.chat_pipeline.types import ChatManage, EventType


def test_consolidated_stages():
    chat = ChatManage(knowledge_base_ids=["kb"], intent="")
    assert is_consolidated_retrieval_stage(EventType.CHUNK_SEARCH_PARALLEL, chat)
    assert is_consolidated_retrieval_stage(EventType.CHUNK_RERANK, chat)
    chat.web_search_enabled = True
    assert is_consolidated_retrieval_stage(EventType.WEB_FETCH, chat)
    chat.data_analysis_enabled = True
    assert is_consolidated_retrieval_stage(EventType.DATA_ANALYSIS, chat)
    assert not is_consolidated_retrieval_stage(EventType.INTO_CHAT_MESSAGE, chat)


def test_last_and_close():
    chat = ChatManage(knowledge_base_ids=["kb"])
    stages = [
        EventType.CHUNK_SEARCH_PARALLEL,
        EventType.CHUNK_RERANK,
        EventType.CHUNK_MERGE,
        EventType.FILTER_TOP_K,
        EventType.INTO_CHAT_MESSAGE,
    ]
    last = last_consolidated_retrieval_stage(stages, chat)
    assert last == EventType.FILTER_TOP_K
    assert should_close_retrieval_progress(EventType.FILTER_TOP_K, last, None)
    assert should_close_retrieval_progress(EventType.CHUNK_RERANK, last, ErrSearchNothing)


def test_query_understand_progress_gate():
    assert not should_emit_query_understand_progress(
        ChatManage(enable_rewrite=False)
    )
    assert should_emit_query_understand_progress(ChatManage(enable_rewrite=True))


def test_end_retrieval_search_nothing_zero_count():
    import time

    bus = EventBus(request_id="r1", assistant_message_id="a1")
    chat = ChatManage(
        query="q",
        knowledge_base_ids=["kb"],
        search_result=[{"id": "1", "content": "x"}],
        event_bus=bus,
    )
    prog = begin_retrieval_progress(chat)
    assert prog is not None
    assert any(e["response_type"] == "tool_call" for e in bus.events)
    end_retrieval_progress(
        chat, prog, start=time.monotonic(), stage_err=ErrSearchNothing
    )
    results = [e for e in bus.events if e["response_type"] == "tool_result"]
    assert results
    data = results[-1]["data"]
    assert data["tool_name"] == RETRIEVAL_PROGRESS_TOOL
    assert data["success"] is True
    assert "候选" in data["output"] or "未检索" in data["output"]
    assert data.get("data", {}).get("count") == 0
    assert data.get("data", {}).get("candidate_count") == 1


def test_end_retrieval_success_count():
    import time

    bus = EventBus(request_id="r1")
    chat = ChatManage(
        query="q",
        knowledge_base_ids=["kb"],
        merge_result=[
            {"id": "1", "content": "a"},
            {"id": "2", "content": "b", "knowledge_source": "web_search"},
        ],
        web_search_enabled=True,
        event_bus=bus,
    )
    prog = begin_retrieval_progress(chat)
    end_retrieval_progress(chat, prog, start=time.monotonic(), stage_err=None)
    data = [e for e in bus.events if e["response_type"] == "tool_result"][-1]["data"]
    assert "检索到 2 条" in data["output"]
    assert data["data"]["search_source"] == "mixed"
