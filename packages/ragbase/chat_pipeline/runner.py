"""对照 session_knowledge_qa：组装阶段并执行；ErrSearchNothing → fallback。"""

from __future__ import annotations

import time
from queue import Empty, Queue
from threading import Thread
from typing import Any, Iterator

from ragbase.agent.events import EventBus, complete_event, event, iter_answer_chunks, sse_line
from ragbase.agent.types import CustomAgentConfig
from ragbase.chat_pipeline.completion import PluginChatCompletion
from ragbase.chat_pipeline.data_analysis import PluginDataAnalysis
from ragbase.chat_pipeline.errors import (
    ErrPipelineCancelled,
    ErrSearchNothing,
    PluginError,
)
from ragbase.chat_pipeline.extract_entity import PluginExtractEntity
from ragbase.chat_pipeline.fallback import handle_fallback_response
from ragbase.chat_pipeline.filter_top_k import PluginFilterTopK
from ragbase.chat_pipeline.into_chat import PluginIntoChatMessage
from ragbase.chat_pipeline.load_history import PluginLoadHistory
from ragbase.chat_pipeline.manager import EventManager
from ragbase.chat_pipeline.memory_affinity import PluginMemoryAffinity
from ragbase.chat_pipeline.memory_recall import PluginMemoryRecall
from ragbase.chat_pipeline.merge import PluginMerge
from ragbase.chat_pipeline.query_understand import PluginQueryUnderstand
from ragbase.chat_pipeline.rerank import PluginRerank
from ragbase.chat_pipeline.search import PluginSearch
from ragbase.chat_pipeline.search_entity import PluginSearchEntity
from ragbase.chat_pipeline.search_parallel import PluginSearchParallel
from ragbase.chat_pipeline.types import ChatManage, EventType
from ragbase.chat_pipeline.web_fetch import PluginWebFetch
from ragbase.chat_pipeline.wiki_boost import PluginWikiBoost
from ragbase.services.util import new_id


def pipeline_cancelled(chat: ChatManage, session: Any = None) -> bool:
    """对照流水线阶段里 ctx.Err()：用户停止后不再走 fallback。"""
    if bool(getattr(chat, "cancelled", False)):
        return True
    check = getattr(chat, "cancel_check", None)
    if callable(check):
        try:
            if check():
                return True
        except Exception:
            pass
    mid = str(getattr(chat, "assistant_message_id", "") or "").strip()
    if session is not None and mid:
        try:
            from ragbase.store.db import RagbaseMessage

            row = session.get(RagbaseMessage, mid)
            if row is not None and str(row.run_state or "").lower() in {
                "cancelled",
                "canceled",
            }:
                return True
        except Exception:
            pass
    return False


def has_knowledge_retrieval_scope(
    knowledge_base_ids: list[str] | None,
    knowledge_ids: list[str] | None = None,
    search_targets: list | None = None,
) -> bool:
    """对照 types.HasKnowledgeRetrievalScope。"""
    from ragbase.types.search_scope import has_knowledge_retrieval_scope as _has

    return _has(search_targets, knowledge_base_ids, knowledge_ids)


def _build_manager() -> EventManager:
    mgr = EventManager()
    for plugin in (
        PluginLoadHistory(),
        PluginMemoryRecall(),
        PluginQueryUnderstand(),
        PluginExtractEntity(),  # 同挂 QUERY_UNDERSTAND，注册在改写之后
        PluginSearch(),
        PluginSearchEntity(),
        PluginRerank(),
        # CHUNK_RERANK 链：Rerank → WikiBoost → MemoryAffinity（后者 next() 先跑前者）
        PluginWikiBoost(),
        PluginMemoryAffinity(),
        PluginWebFetch(),
        PluginMerge(),
        PluginFilterTopK(),
        PluginDataAnalysis(),
        PluginIntoChatMessage(),
        PluginChatCompletion(),
    ):
        mgr.register(plugin)
    mgr.register(PluginSearchParallel(mgr))
    return mgr


def chat_manage_from_agent(
    *,
    query: str,
    config: CustomAgentConfig,
    knowledge_base_ids: list[str],
    knowledge_ids: list[str] | None = None,
    session_id: str = "",
    db_session: Any = None,
) -> ChatManage:
    # 对照官方：先 conversation 默认，再智能体覆盖
    from ragbase.services.session_qa_helpers import (
        apply_agent_overrides_to_chat_manage,
        chat_manage_from_conversation,
    )

    from ragbase.types.search_scope import build_search_targets

    cm = chat_manage_from_conversation(
        query=query,
        knowledge_base_ids=knowledge_base_ids,
        knowledge_ids=knowledge_ids,
        session_id=session_id,
        chat_model_id=config.resolved_model_id(),
    )
    if db_session is not None:
        from ragbase.services.search_targets import build_search_targets_for_session

        cm.search_targets = build_search_targets_for_session(
            db_session,
            knowledge_base_ids=knowledge_base_ids,
            knowledge_ids=knowledge_ids,
        )  # 失败向上抛，由入口处理
    else:
        cm.search_targets = build_search_targets(
            knowledge_base_ids=knowledge_base_ids,
            knowledge_ids=knowledge_ids,
        )
    return apply_agent_overrides_to_chat_manage(cm, config)


def build_pure_chat_user_content(chat: ChatManage) -> str:
    """对照纯聊天路径：query + 图片描述 + 引用 + 附件。"""
    from ragbase.types.message_attachment import build_attachments_prompt, coerce_attachments

    user_content = chat.query or ""
    if chat.image_description and not chat.chat_model_supports_vision:
        user_content += f"\n\n[用户上传图片内容]\n{chat.image_description}"
    if chat.quoted_context:
        user_content += f"\n\n{chat.quoted_context}"
    atts = coerce_attachments(chat.attachments)
    if atts:
        user_content += build_attachments_prompt(atts)
    return user_content


def assemble_pipeline(chat: ChatManage) -> list[str]:
    """对照 session_knowledge_qa 的 pipeline 组装。"""
    # 官方：SearchTargets 也参与判定，避免仅标签提及被误降成纯聊天
    has_kb = has_knowledge_retrieval_scope(
        chat.knowledge_base_ids,
        chat.knowledge_ids,
        chat.search_targets,
    )
    needs_rag = has_kb or chat.web_search_enabled
    has_history = int(chat.max_rounds or 0) > 0
    # 官方：LOAD_HISTORY? → MEMORY_RECALL → …（记忆总是挂上，无服务则插件内跳过）
    if not needs_rag:
        chat.user_content = build_pure_chat_user_content(chat)
        stages = []
        if has_history:
            stages.append(EventType.LOAD_HISTORY)
        stages.append(EventType.MEMORY_RECALL)
        stages.append(EventType.CHAT_COMPLETION_STREAM)
        return stages
    stages = []
    if has_history:
        stages.append(EventType.LOAD_HISTORY)
    stages.append(EventType.MEMORY_RECALL)
    # 官方：仅 RAG 路径挂 QUERY_UNDERSTAND
    stages.append(EventType.QUERY_UNDERSTAND)
    stages.extend(
        [
            EventType.CHUNK_SEARCH_PARALLEL,
            EventType.CHUNK_RERANK,
        ]
    )
    # 官方：webSearchEnabled 时挂 WEB_FETCH；插件内部再看 web_fetch_enabled
    if chat.web_search_enabled:
        stages.append(EventType.WEB_FETCH)
    stages.extend(
        [
            EventType.CHUNK_MERGE,
            EventType.FILTER_TOP_K,
        ]
    )
    if chat.data_analysis_enabled:
        stages.append(EventType.DATA_ANALYSIS)
    stages.extend(
        [
            EventType.INTO_CHAT_MESSAGE,
            EventType.CHAT_COMPLETION_STREAM,
        ]
    )
    return stages


def run_pipeline_stages(
    *,
    session: Any,
    retrieve: Any,
    chat: ChatManage,
    skip_stream: bool = False,
) -> PluginError | None:
    from ragbase.chat_pipeline import progress as prog

    mgr = _build_manager()
    stages = assemble_pipeline(chat)
    last_retrieval = prog.last_consolidated_retrieval_stage(stages, chat)
    retrieval_progress = None
    retrieval_start = 0.0
    understand_progress = None
    understand_start = 0.0

    for stage in stages:
        if skip_stream and stage == EventType.CHAT_COMPLETION_STREAM:
            continue

        # 官方：每阶段前看取消；取消优先于 ErrSearchNothing → fallback
        if pipeline_cancelled(chat, session):
            if retrieval_progress is not None:
                prog.end_retrieval_progress(
                    chat, retrieval_progress, retrieval_start, ErrPipelineCancelled
                )
            return ErrPipelineCancelled

        if (
            stage == EventType.QUERY_UNDERSTAND
            and prog.should_emit_query_understand_progress(chat)
        ):
            understand_start = time.monotonic()
            understand_progress = prog.begin_query_understand_progress(chat)

        if (
            prog.is_consolidated_retrieval_stage(stage, chat)
            and retrieval_progress is None
        ):
            retrieval_start = time.monotonic()
            retrieval_progress = prog.begin_retrieval_progress(chat)

        err = mgr.trigger(stage, chat, session=session, retrieve=retrieve)

        if understand_progress is not None and stage == EventType.QUERY_UNDERSTAND:
            prog.end_query_understand_progress(
                chat, understand_progress, understand_start, err
            )
            understand_progress = None

        is_nothing = err is ErrSearchNothing or (
            isinstance(err, PluginError) and err.error_type == "search_nothing"
        )
        if err is not None and not is_nothing:
            if retrieval_progress is not None and prog.should_close_retrieval_progress(
                stage, last_retrieval, err
            ):
                prog.end_retrieval_progress(
                    chat, retrieval_progress, retrieval_start, err
                )
                retrieval_progress = None
            return err

        # 官方：取消检查必须在 ErrSearchNothing 兜底之前，避免停答后写出固定兜底文
        if pipeline_cancelled(chat, session):
            if retrieval_progress is not None:
                prog.end_retrieval_progress(
                    chat, retrieval_progress, retrieval_start, ErrPipelineCancelled
                )
            return ErrPipelineCancelled

        if is_nothing:
            if retrieval_progress is not None:
                prog.end_retrieval_progress(
                    chat, retrieval_progress, retrieval_start, ErrSearchNothing
                )
                retrieval_progress = None
            # 官方：兜底后流水线返回成功；答案经 EventBus / chat_response 发出
            handle_fallback_response(session, chat)
            chat.final_refs = []
            return None

        if retrieval_progress is not None and prog.should_close_retrieval_progress(
            stage, last_retrieval, None
        ):
            prog.end_retrieval_progress(
                chat, retrieval_progress, retrieval_start, None
            )
            retrieval_progress = None
    return None


def _trigger_stream(
    *,
    session: Any,
    retrieve: Any,
    chat: ChatManage,
) -> PluginError | None:
    mgr = _build_manager()
    return mgr.trigger(
        EventType.CHAT_COMPLETION_STREAM,
        chat,
        session=session,
        retrieve=retrieve,
    )


def run_knowledge_qa_pipeline(
    *,
    session: Any,
    retrieve: Any,
    config: CustomAgentConfig,
    query: str,
    knowledge_base_ids: list[str],
    knowledge_ids: list[str] | None = None,
    req_id: str | None = None,
    assistant_message_id: str | None = None,
    session_id: str = "",
    image_description: str = "",
    quoted_context: str = "",
    attachments: list | None = None,
    chat_model_supports_vision: bool = False,
    chat: ChatManage | None = None,
    user_message_id: str = "",
) -> Iterator[str]:
    """SSE 出口：检索阶段同步；CHAT_COMPLETION_STREAM 真 token 流式。

    若传入已组装好的 chat（KnowledgeQA 入口），则不再用 agent 重建，避免丢掉
    联网开关 / SearchTargets / 视觉能力等入口字段。
    """
    req_id = req_id or new_id()
    assistant_message_id = assistant_message_id or new_id()
    event_id = f"ans-{new_id()[:8]}"

    yield sse_line(
        event("agent_query", req_id=req_id, assistant_message_id=assistant_message_id)
    )

    if chat is None:
        chat = chat_manage_from_agent(
            query=query,
            config=config,
            knowledge_base_ids=knowledge_base_ids,
            knowledge_ids=knowledge_ids,
            session_id=session_id,
            db_session=session,
        )
        chat.image_description = image_description or ""
        chat.quoted_context = quoted_context or ""
        chat.attachments = list(attachments or [])
        chat.chat_model_supports_vision = bool(chat_model_supports_vision)
        if user_message_id:
            chat.user_message_id = user_message_id
    else:
        # 入口已组装；补齐会话 id，避免空 session_id
        if session_id and not chat.session_id:
            chat.session_id = session_id
        if query and not chat.query:
            chat.query = query
            chat.rewrite_query = chat.rewrite_query or query
    if user_message_id:
        chat.user_message_id = user_message_id

    # 官方进度：挂 EventBus，阶段内发 knowledge_search / query_understand
    bus = EventBus(request_id=req_id, assistant_message_id=assistant_message_id)
    progress_buf: list[dict[str, Any]] = []
    bus.subscribe(lambda payload: progress_buf.append(payload))
    chat.event_bus = bus
    chat.assistant_message_id = assistant_message_id

    # 检索等阶段先跑完；流式阶段单独触发（官方：references 紧挨流式前发出）
    err = run_pipeline_stages(
        session=session, retrieve=retrieve, chat=chat, skip_stream=True
    )
    if err is ErrPipelineCancelled or (
        isinstance(err, PluginError) and err.error_type == "pipeline_cancelled"
    ):
        yield sse_line(
            complete_event(
                req_id,
                assistant_message_id=assistant_message_id,
                answer="",
                refs=[],
            )
        )
        return
    for payload in progress_buf:
        yield sse_line(payload)
    progress_buf.clear()

    refs = list(chat.final_refs or [])
    # 兜底已写好 chat_response / 已往 bus 发 is_fallback，不再走检索后的正常流式
    stream_needed = err is None and not bool(getattr(chat, "is_fallback", False))

    if refs:
        yield sse_line(
            event(
                "references",
                req_id=req_id,
                assistant_message_id=assistant_message_id,
                data={"knowledge_references": refs, "references": refs},
            )
        )

    answer = chat.chat_response or ""
    if err is not None and err is not ErrSearchNothing and getattr(err, "error_type", "") != "search_nothing":
        answer = answer or f"问答失败：{err.description}"
        stream_needed = False

    # 兜底阶段若已通过 bus 发出 answer，再补齐到 SSE 缓冲
    if getattr(chat, "is_fallback", False):
        for payload in list(progress_buf):
            yield sse_line(payload)
        progress_buf.clear()
        # 若 bus 未带出完整答案，再发一条带 is_fallback 的收尾
        has_fallback_answer = any(
            p.get("response_type") == "answer" and p.get("done") for p in bus.events
        )
        if not has_fallback_answer and answer:
            yield sse_line(
                event(
                    "answer",
                    req_id=req_id,
                    content=answer,
                    done=True,
                    data={"event_id": event_id, "is_fallback": True},
                    assistant_message_id=assistant_message_id,
                    is_fallback=True,
                )
            )
        yield sse_line(
            complete_event(
                req_id,
                assistant_message_id=assistant_message_id,
                answer=answer,
                refs=refs,
            )
        )
        return

    if stream_needed:
        token_q: Queue = Queue()

        def sink(delta: str, *, done: bool = False) -> None:
            token_q.put(("tok", delta, done))

        chat.token_sink = sink

        holder: dict[str, Any] = {"err": None}

        def _run() -> None:
            try:
                holder["err"] = _trigger_stream(
                    session=session, retrieve=retrieve, chat=chat
                )
            except Exception as exc:  # noqa: BLE001
                holder["err"] = PluginError(str(exc), "model_call_failed", err=exc)
            finally:
                token_q.put(("end", None, True))

        th = Thread(target=_run, daemon=True)
        th.start()
        produced = False
        while True:
            try:
                kind, delta, done_flag = token_q.get(timeout=180)
            except Empty:
                break
            if kind == "end":
                break
            if kind == "tok" and delta:
                produced = True
                yield sse_line(
                    event(
                        "answer",
                        req_id=req_id,
                        content=delta,
                        done=False,
                        data={"event_id": event_id},
                        assistant_message_id=assistant_message_id,
                    )
                )
            _ = done_flag
        th.join(timeout=5)
        answer = chat.chat_response or answer
        stream_err = holder.get("err")
        if stream_err is not None and not answer:
            answer = f"问答失败：{getattr(stream_err, 'description', stream_err)}"
        if not produced and answer:
            # 流式未吐字但有整段答案：兜底切块发出（极少路径）
            for ev in iter_answer_chunks(
                req_id,
                answer,
                event_id=event_id,
                refs=refs,
                assistant_message_id=assistant_message_id,
            ):
                if ev.get("done"):
                    continue
                yield sse_line(ev)
        yield sse_line(
            event(
                "answer",
                req_id=req_id,
                content="",
                done=True,
                data={"event_id": event_id, "knowledge_references": refs},
                assistant_message_id=assistant_message_id,
            )
        )
    else:
        for ev in iter_answer_chunks(
            req_id,
            answer,
            event_id=event_id,
            refs=refs,
            assistant_message_id=assistant_message_id,
        ):
            yield sse_line(ev)

    yield sse_line(
        complete_event(
            req_id,
            assistant_message_id=assistant_message_id,
            answer=answer,
            refs=refs,
        )
    )
