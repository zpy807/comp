"""对照 chat_pipeline/progress.go：检索/理解进度 tool_call。"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from ragbase.chat_pipeline.errors import ErrSearchNothing, PluginError
from ragbase.chat_pipeline.types import ChatManage, EventType
from ragbase.types.search_scope import has_knowledge_retrieval_scope

# 官方 progress.go：retrievalProgressTool = "knowledge_search"（前端可映射 search_knowledge）
RETRIEVAL_PROGRESS_TOOL = "knowledge_search"
QUERY_UNDERSTAND_PROGRESS_TOOL = "query_understand"

_SOURCE_KNOWLEDGE = "knowledge"
_SOURCE_WEB = "web"
_SOURCE_MIXED = "mixed"


@dataclass
class StageProgress:
    tool_call_id: str
    tool_name: str


def should_emit_query_understand_progress(chat: ChatManage | None) -> bool:
    if chat is None:
        return False
    has_images = bool(getattr(chat, "images", None))
    return bool(chat.enable_rewrite) or has_images


def is_consolidated_retrieval_stage(stage: str, chat: ChatManage | None) -> bool:
    if chat is None:
        return False
    if stage in (
        EventType.CHUNK_SEARCH_PARALLEL,
        EventType.CHUNK_RERANK,
        EventType.CHUNK_MERGE,
        EventType.FILTER_TOP_K,
    ):
        return chat.needs_retrieval()
    if stage == EventType.WEB_FETCH:
        return bool(chat.web_search_enabled)
    if stage == EventType.DATA_ANALYSIS:
        return bool(chat.data_analysis_enabled) and chat.needs_retrieval()
    return False


def last_consolidated_retrieval_stage(
    event_list: list[str], chat: ChatManage
) -> str:
    last = ""
    for stage in event_list:
        if is_consolidated_retrieval_stage(stage, chat):
            last = stage
    return last


def should_close_retrieval_progress(
    stage: str, last_retrieval_stage: str, stage_err: PluginError | None
) -> bool:
    return stage == last_retrieval_stage or stage_err is not None


def _emit_tool_call(chat: ChatManage, *, tool_call_id: str, tool_name: str, arguments: dict) -> None:
    bus = chat.event_bus
    if bus is None:
        return
    bus.tool_call(tool_call_id=tool_call_id, tool_name=tool_name, arguments=arguments)


def _emit_tool_result(
    chat: ChatManage,
    *,
    tool_call_id: str,
    tool_name: str,
    output: str = "",
    success: bool = True,
    error: str = "",
    data: dict | None = None,
    duration_ms: int = 0,
) -> None:
    bus = chat.event_bus
    if bus is None:
        return
    payload = {
        "tool_call_id": tool_call_id,
        "tool_name": tool_name,
        "output": output,
        "success": success,
        "error": error,
        "pending": False,
        "duration": duration_ms,
    }
    if data:
        payload["data"] = data
    bus.emit("tool_result", data=payload)


def retrieval_search_source(chat: ChatManage) -> str:
    has_kb = has_knowledge_retrieval_scope(
        chat.search_targets, chat.knowledge_base_ids, chat.knowledge_ids
    )
    has_web = bool(chat.web_search_enabled)
    if has_kb and has_web:
        return _SOURCE_MIXED
    if has_web:
        return _SOURCE_WEB
    return _SOURCE_KNOWLEDGE


def begin_retrieval_progress(chat: ChatManage) -> StageProgress | None:
    if chat.event_bus is None:
        return None
    tool_call_id = str(uuid4())
    args: dict[str, Any] = {"search_source": retrieval_search_source(chat)}
    q = (chat.rewrite_query or chat.query or "").strip()
    if q:
        args["query"] = q
    _emit_tool_call(
        chat,
        tool_call_id=tool_call_id,
        tool_name=RETRIEVAL_PROGRESS_TOOL,
        arguments=args,
    )
    return StageProgress(tool_call_id=tool_call_id, tool_name=RETRIEVAL_PROGRESS_TOOL)


def begin_query_understand_progress(chat: ChatManage) -> StageProgress | None:
    if chat.event_bus is None or not should_emit_query_understand_progress(chat):
        return None
    tool_call_id = str(uuid4())
    args: dict[str, Any] = {}
    if chat.query:
        args["query"] = chat.query
    _emit_tool_call(
        chat,
        tool_call_id=tool_call_id,
        tool_name=QUERY_UNDERSTAND_PROGRESS_TOOL,
        arguments=args,
    )
    return StageProgress(
        tool_call_id=tool_call_id, tool_name=QUERY_UNDERSTAND_PROGRESS_TOOL
    )


def end_query_understand_progress(
    chat: ChatManage,
    progress: StageProgress | None,
    start: float,
    stage_err: PluginError | None,
) -> None:
    if progress is None or chat.event_bus is None:
        return
    success = stage_err is None
    _emit_tool_result(
        chat,
        tool_call_id=progress.tool_call_id,
        tool_name=QUERY_UNDERSTAND_PROGRESS_TOOL,
        output="已完成问题理解" if success else "",
        success=success,
        error="" if success else str(getattr(stage_err, "description", stage_err) or ""),
        duration_ms=int((time.monotonic() - start) * 1000),
    )


def _is_web_hit(result: dict[str, Any]) -> bool:
    if str(result.get("chunk_type") or "").lower() == "web_search":
        return True
    return str(result.get("knowledge_source") or "").lower() == "web_search"


def _retrieval_results(chat: ChatManage) -> list[dict[str, Any]]:
    if chat.merge_result:
        return list(chat.merge_result)
    if chat.rerank_result:
        return list(chat.rerank_result)
    return list(chat.search_result or [])


def _retrieval_breakdown(chat: ChatManage) -> tuple[int, int, int]:
    total = doc_count = web_count = 0
    for r in _retrieval_results(chat):
        if not r:
            continue
        total += 1
        if _is_web_hit(r):
            web_count += 1
        else:
            doc_count += 1
    return total, doc_count, web_count


def end_retrieval_progress(
    chat: ChatManage,
    progress: StageProgress | None,
    start: float,
    stage_err: PluginError | None,
) -> None:
    if progress is None or chat.event_bus is None:
        return
    count, doc_count, web_count = _retrieval_breakdown(chat)
    candidate_count = 0
    is_nothing = stage_err is ErrSearchNothing or (
        isinstance(stage_err, PluginError) and stage_err.error_type == "search_nothing"
    )
    if is_nothing:
        candidate_count = count
        count, doc_count, web_count = 0, 0, 0

    search_source = retrieval_search_source(chat)
    if count > 0:
        if doc_count > 0 and web_count > 0:
            search_source = _SOURCE_MIXED
        elif web_count > 0:
            search_source = _SOURCE_WEB
        else:
            search_source = _SOURCE_KNOWLEDGE

    success = stage_err is None or is_nothing
    if success:
        if count > 0:
            output = f"检索到 {count} 条相关内容"
        elif candidate_count > 0:
            output = f"命中 {candidate_count} 条候选，相关性不足，未用于回答"
        else:
            output = "未检索到相关内容"
    else:
        output = ""

    err_msg = ""
    if not success and stage_err is not None:
        err_msg = str(getattr(stage_err, "description", stage_err) or "")

    _emit_tool_result(
        chat,
        tool_call_id=progress.tool_call_id,
        tool_name=RETRIEVAL_PROGRESS_TOOL,
        output=output,
        success=success,
        error=err_msg,
        duration_ms=int((time.monotonic() - start) * 1000),
        data={
            "count": count,
            "doc_count": doc_count,
            "web_count": web_count,
            "search_source": search_source,
            "candidate_count": candidate_count,
        },
    )
