"""AgentEngine：ReAct 主循环，产出 SSE 字符串。

对齐 page_flow：
  engine = AgentEngine(session=..., knowledge=..., chunks=..., retrieve=..., config=..., ...)
  for line in engine.run(query, req_id=..., assistant_message_id=...): yield line
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Iterator
from uuid import uuid4

from weknora.agent.checkpoint import (
    PendingCall,
    RunSnapshot,
    get_checkpoint_store,
    steps_to_dicts,
)
from weknora.agent.errors import ConfigError
from weknora.agent.events import EventBus, complete_event, event, sse_line
from weknora.agent.history import load_agent_history
from weknora.agent.scope import validate_scope_a_config
from weknora.agent.tools.registry import ToolContext, ToolRegistry, WRITE_TOOLS, build_registry
from weknora.agent.types import (
    ACCESS_CONFIRM,
    AGENT_MODE_SMART_REASONING,
    AgentState,
    AgentStep,
    CustomAgentConfig,
    ToolCall,
    ToolResult,
    effective_allowed_tools,
)
from weknora.models.runtime import get_chat
from weknora.models.runtime.config import RuntimeConfig

_TOOL_CALL_RE = re.compile(
    r"TOOL_CALL\s*:\s*(\w+)\s*(?:\((.*?)\))?",
    re.IGNORECASE | re.DOTALL,
)
_FINAL_RE = re.compile(r"FINAL_ANSWER\s*:\s*(.*)", re.IGNORECASE | re.DOTALL)


def _resolve_chat(session: Any, model_id: str):
    mid = (model_id or "").strip() or "local-summary"
    if mid == "local-summary":
        return get_chat(
            RuntimeConfig(
                model_id="local-summary",
                model_name="local-summary",
                model_type="KnowledgeQA",
                source="local",
            )
        )
    from weknora.services.model import ModelService

    return get_chat(ModelService(session).GetModelByID(mid))


def _parse_text_protocol(content: str) -> tuple[str, list[dict[str, Any]]]:
    text = content or ""
    final_m = _FINAL_RE.search(text)
    if final_m and not _TOOL_CALL_RE.search(text):
        return final_m.group(1).strip(), []
    calls = []
    for i, m in enumerate(_TOOL_CALL_RE.finditer(text)):
        name = m.group(1)
        arg_raw = (m.group(2) or "").strip()
        args: dict[str, Any] = {}
        if arg_raw:
            try:
                args = json.loads(arg_raw)
            except json.JSONDecodeError:
                if "=" in arg_raw:
                    k, _, v = arg_raw.partition("=")
                    args[k.strip()] = v.strip().strip("\"'")
                else:
                    args["query"] = arg_raw
        calls.append({"id": f"call-{i}", "name": name, "arguments": args})
    thought = _TOOL_CALL_RE.sub("", text).strip()
    thought = _FINAL_RE.sub("", thought).strip()
    return thought, calls


def is_smart_reasoning(config: CustomAgentConfig | dict | None) -> bool:
    if isinstance(config, CustomAgentConfig):
        return config.agent_mode == AGENT_MODE_SMART_REASONING
    return CustomAgentConfig.from_dict(config).agent_mode == AGENT_MODE_SMART_REASONING


def _call_id() -> str:
    return f"call_{uuid4().hex[:12]}"


def _is_pending_result(result: ToolResult) -> bool:
    if not isinstance(result.data, dict):
        return False
    return bool(
        result.data.get("requires_approval")
        or result.data.get("status") in ("waiting_human", "pending")
    )


class AgentEngine:
    def __init__(
        self,
        *,
        session: Any = None,
        knowledge: Any = None,
        chunks: Any = None,
        retrieve: Any = None,
        config: CustomAgentConfig | None = None,
        knowledge_base_ids: list[str] | None = None,
        knowledge_ids: list[str] | None = None,
        session_id: str = "",
        messages_by_session: dict | None = None,
        pending_store: Any | None = None,
        chat_fn: Callable[..., dict[str, Any]] | None = None,
        chat_model: Any | None = None,
        tool_registry: ToolRegistry | None = None,
        event_sink: Callable[[dict[str, Any]], None] | None = None,
    ):
        self.session = session
        self.knowledge = knowledge
        self.chunks = chunks
        self.retrieve = retrieve
        self.config = (config or CustomAgentConfig()).ensure_defaults()
        self.knowledge_base_ids = list(knowledge_base_ids or [])
        self.knowledge_ids = list(knowledge_ids or [])
        self.session_id = session_id
        self.messages_by_session = messages_by_session or {}
        self._event_sink = event_sink
        # pending_store 可能是 PromptStore 或 dict
        if pending_store is None:
            self.pending_map: dict[str, dict[str, Any]] = {}
            self._prompt_store = None
        elif isinstance(pending_store, dict):
            self.pending_map = pending_store
            self._prompt_store = None
        else:
            self.pending_map = {}
            self._prompt_store = pending_store
        self.chat_fn = chat_fn
        self.chat_model = chat_model
        self.tool_registry = tool_registry or build_registry(self.config.allowed_tools)
        self._req_id = ""
        self._assistant_message_id = ""
        self._query = ""

    def _tool_ctx(self, bus: EventBus) -> ToolContext:
        def emit_prompt(payload: dict[str, Any]) -> None:
            card = {
                "type": "agent_prompt_required",
                "pending_id": payload.get("pending_id"),
                "kind": payload.get("kind") or "ask_user",
                "question": (payload.get("request") or {}).get("question")
                or payload.get("question")
                or "",
                "request": payload.get("request")
                or {"question": payload.get("question") or ""},
                "tool_call_id": payload.get("tool_call_id") or "",
                "tool_name": "ask_user",
                "suspendable": True,
            }
            bus.agent_prompt_required(card)
            self._persist_pending(
                {
                    "pending_id": payload.get("pending_id"),
                    "kind": payload.get("kind") or "ask_user",
                    "question": card["question"],
                    "request": card["request"],
                    "tool_call_id": payload.get("tool_call_id") or "",
                    "tool_name": "ask_user",
                    "status": "pending",
                    "assistant_message_id": self._assistant_message_id,
                    "session_id": self.session_id,
                }
            )

        def emit_approval(payload: dict[str, Any]) -> None:
            args = payload.get("args") or {}
            card = {
                "type": "tool_approval_required",
                "pending_id": payload.get("pending_id"),
                "kind": "tool_approval",
                "service_name": "WeKnora",
                "mcp_tool_name": payload.get("tool_name") or "",
                "description": payload.get("description")
                or f"确认执行 {payload.get('tool_name')}",
                "args_json": payload.get("args_json")
                or json.dumps(args, ensure_ascii=False),
                "tool_call_id": payload.get("tool_call_id") or "",
                "tool_name": payload.get("tool_name"),
                "arguments": args,
                "suspendable": True,
            }
            bus.tool_approval_required(card)
            self._persist_pending(
                {
                    "pending_id": payload.get("pending_id"),
                    "kind": "tool_approval",
                    "question": card["description"],
                    "tool_name": payload.get("tool_name"),
                    "tool_call_id": payload.get("tool_call_id") or "",
                    "arguments": args,
                    "status": "pending",
                    "assistant_message_id": self._assistant_message_id,
                    "session_id": self.session_id,
                }
            )

        ctx = ToolContext(
            session=self.session,
            knowledge=self.knowledge,
            chunks=self.chunks,
            retrieve=self.retrieve,
            access_level=self.config.access_level or ACCESS_CONFIRM,
            knowledge_base_ids=self.knowledge_base_ids,
            knowledge_ids=self.knowledge_ids,
            session_id=self.session_id,
            messages_by_session=self.messages_by_session,
            emit_prompt=emit_prompt,
            emit_approval=emit_approval,
            pending_store=self.pending_map,
        )
        # 协作 / 数据分析等可挂额外字段
        ctx.engine = self  # type: ignore[attr-defined]
        ctx.event_bus = bus  # type: ignore[attr-defined]
        return ctx

    def _persist_pending(self, row: dict[str, Any]) -> None:
        pid = str(row.get("pending_id") or "")
        if not pid:
            return
        self.pending_map[pid] = dict(row)
        store = self._prompt_store
        if store is not None and hasattr(store, "create"):
            store.create(row)

    def run(
        self,
        query: str,
        *,
        req_id: str = "",
        assistant_message_id: str = "",
    ) -> Iterator[str]:
        bus = EventBus(request_id=req_id, assistant_message_id=assistant_message_id)
        collected: list[dict[str, Any]] = []
        bus.subscribe(collected.append)
        if self._event_sink:
            bus.subscribe(self._event_sink)

        validate_scope_a_config(self.config)
        self._req_id = req_id
        self._assistant_message_id = assistant_message_id
        self._query = query

        yield sse_line(
            event(
                "agent_query",
                req_id=req_id,
                assistant_message_id=assistant_message_id,
            )
        )

        history = load_agent_history(
            self.messages_by_session.get(self.session_id) or [],
            max_turns=max(1, int(self.config.history_turns or 5)),
            retain_retrieval_history=bool(self.config.retain_retrieval_history),
        )
        self._execute(query, bus, history)

        for ev in collected:
            yield sse_line(ev)

        if not any(e.get("response_type") == "complete" for e in collected):
            if any(e.get("response_type") == "run_suspended" for e in collected):
                return
            yield sse_line(
                complete_event(
                    req_id,
                    assistant_message_id=assistant_message_id,
                    answer="",
                    refs=[],
                    agent_steps=[],
                )
            )

    def Execute(self, query: str, **kwargs: Any) -> AgentState:
        bus = kwargs.get("event_bus") or EventBus()
        if self._event_sink:
            bus.subscribe(self._event_sink)
        history = kwargs.get("llm_context") or []
        self._req_id = bus.request_id
        self._assistant_message_id = bus.assistant_message_id
        self._query = query
        return self._execute(query, bus, history)

    execute = Execute

    def resume(
        self,
        snapshot: RunSnapshot | dict[str, Any],
        resolution: dict[str, Any],
        *,
        event_bus: EventBus | None = None,
    ) -> AgentState:
        """注入人工答复后继续 ReAct。"""
        snap = (
            snapshot
            if isinstance(snapshot, RunSnapshot)
            else RunSnapshot.from_dict(snapshot)
        )
        bus = event_bus or EventBus(
            request_id=snap.request_id,
            assistant_message_id=snap.assistant_message_id,
        )
        if self._event_sink:
            bus.subscribe(self._event_sink)
        self._req_id = snap.request_id
        self._assistant_message_id = snap.assistant_message_id
        self._query = snap.query
        self.session_id = snap.session_id or self.session_id
        if snap.config:
            self.config = snap.config_obj()
        if snap.knowledge_base_ids:
            self.knowledge_base_ids = list(snap.knowledge_base_ids)
        if snap.knowledge_ids:
            self.knowledge_ids = list(snap.knowledge_ids)

        state = AgentState(
            current_round=snap.current_round,
            knowledge_refs=list(snap.knowledge_refs),
        )
        # 恢复已完成步骤（仅用于 complete 元数据）
        for sd in snap.completed_steps:
            step = AgentStep(
                iteration=int(sd.get("iteration") or 0),
                thought=str(sd.get("thought") or ""),
            )
            for tc in sd.get("tool_calls") or []:
                step.tool_calls.append(
                    ToolCall(
                        id=str(tc.get("id") or ""),
                        name=str(tc.get("name") or ""),
                        args=dict(tc.get("args") or {}),
                        result=ToolResult(**(tc.get("result") or {}))
                        if isinstance(tc.get("result"), dict)
                        else None,
                    )
                )
            state.round_steps.append(step)

        messages = [dict(m) for m in snap.messages]
        ctx = self._tool_ctx(bus)

        kind = snap.kind or str(resolution.get("kind") or "ask_user")
        pending_id = snap.pending_id
        bus.run_resumed(pending_id=pending_id)

        if kind == "tool_approval":
            decision = str(
                resolution.get("decision")
                or (resolution.get("response") or {}).get("decision")
                or ""
            ).lower()
            approved = decision in ("approve", "approved", "allow", "true", "1")
            bus.tool_approval_resolved(
                pending_id=pending_id,
                approved=approved,
                reason=str(resolution.get("reason") or ""),
            )
            result = self._resolve_approval_result(snap, resolution, ctx, approved)
        else:
            response = dict(resolution.get("response") or resolution)
            declined = bool(response.get("declined"))
            bus.agent_prompt_resolved(
                pending_id=pending_id,
                answered=not declined,
                response=response,
                reason="declined" if declined else "",
            )
            result = self._resolve_ask_result(snap, response)

        # 完成被打断轮次：已完成工具 + 当前阻塞工具 + 后续工具
        step = AgentStep(iteration=state.current_round, thought=snap.thought)
        asst_tc = []
        observe = []
        for i, call in enumerate(snap.pending_calls):
            asst_tc.append(
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": json.dumps(call.arguments, ensure_ascii=False),
                    },
                }
            )
            if i < snap.blocked_index:
                prev = snap.done_results[i] if i < len(snap.done_results) else {}
                prev_result = ToolResult(
                    success=bool(prev.get("success", True)),
                    output=str(prev.get("output") or ""),
                    error=str(prev.get("error") or ""),
                    data=prev.get("data"),
                )
                step.tool_calls.append(
                    ToolCall(id=call.id, name=call.name, args=call.arguments, result=prev_result)
                )
                observe.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": prev_result.output or prev_result.error or "",
                    }
                )
                continue
            if i == snap.blocked_index:
                bus.tool_result(
                    tool_call_id=call.id,
                    tool_name=call.name,
                    output=result.output or result.error or "",
                    success=bool(result.success),
                    error=result.error or "",
                    pending=False,
                )
                step.tool_calls.append(
                    ToolCall(id=call.id, name=call.name, args=call.arguments, result=result)
                )
                observe.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": result.output or result.error or "",
                    }
                )
                continue
            # 阻塞点之后的工具继续执行
            args = dict(call.arguments)
            if call.name == "ask_user":
                args["tool_call_id"] = call.id
            try:
                r = self.tool_registry.execute(ctx, call.name, args)
            except ConfigError as exc:
                r = ToolResult(success=False, error=str(exc), output=str(exc))
            if _is_pending_result(r):
                # 再次挂起
                self._suspend_from_partial(
                    state=state,
                    bus=bus,
                    messages=messages,
                    step=step,
                    pending_calls=snap.pending_calls,
                    blocked_index=i,
                    done_results=[
                        *(snap.done_results[: snap.blocked_index]),
                        result.to_dict(),
                        *[
                            tc.result.to_dict()
                            for tc in step.tool_calls[snap.blocked_index + 1 :]
                            if tc.result
                        ],
                    ],
                    result=r,
                    thought=snap.thought,
                    asst_tc=asst_tc,
                    observe=observe,
                )
                return state
            bus.tool_result(
                tool_call_id=call.id,
                tool_name=call.name,
                output=r.output or r.error or "",
                success=bool(r.success),
                error=r.error or "",
            )
            step.tool_calls.append(
                ToolCall(id=call.id, name=call.name, args=call.arguments, result=r)
            )
            observe.append(
                {"role": "tool", "tool_call_id": call.id, "content": r.output or r.error or ""}
            )

        state.round_steps.append(step)
        # 消息：快照里已有 assistant tool_calls 之前的内容；补上本轮 assistant + tool
        if not any(m.get("role") == "assistant" and m.get("tool_calls") for m in messages[-3:]):
            messages.append(
                {
                    "role": "assistant",
                    "content": snap.thought or None,
                    "tool_calls": asst_tc,
                }
            )
        messages.extend(observe)
        state.current_round += 1

        try:
            max_iter = self._clamp_iterations()
            while state.current_round < max_iter and not state.is_complete and not state.suspended:
                outcome = self._run_iteration(state, messages, bus, ctx)
                if outcome == "break":
                    break
                state.current_round += 1
            if not state.is_complete and not state.suspended:
                if not state.final_answer:
                    state.final_answer = (
                        self._synthesize_from_tools(state)
                        or "已达到最大推理轮次，请缩小问题范围后重试。"
                    )
                bus.final_answer(state.final_answer, done=True)
                state.is_complete = True
        except ConfigError as exc:
            bus.error(str(exc))
            state.final_answer = str(exc)
            state.is_complete = True
        except Exception as exc:  # noqa: BLE001
            bus.error(str(exc))
            state.final_answer = state.final_answer or f"执行出错：{exc}"
            state.is_complete = True

        if not state.suspended:
            bus.complete(
                final_content=state.final_answer,
                agent_steps=[s.to_dict() for s in state.round_steps],
                knowledge_references=state.knowledge_refs,
            )
        return state

    def _resolve_ask_result(self, snap: RunSnapshot, response: dict[str, Any]) -> ToolResult:
        if response.get("declined"):
            return ToolResult(
                success=False,
                output="用户拒绝回答",
                error="user declined",
                data={"declined": True, "response": response},
            )
        answer = (
            response.get("answer")
            or response.get("text")
            or response.get("selected")
            or json.dumps(response, ensure_ascii=False)
        )
        if isinstance(answer, list):
            answer = ", ".join(str(x) for x in answer)
        text = str(answer)
        return ToolResult(
            success=True,
            output=f"用户回答：{text}",
            data={"answer": text, "response": response},
        )

    def _resolve_approval_result(
        self,
        snap: RunSnapshot,
        resolution: dict[str, Any],
        ctx: ToolContext,
        approved: bool,
    ) -> ToolResult:
        call = snap.pending_calls[snap.blocked_index]
        if not approved:
            return ToolResult(
                success=False,
                output=f"用户拒绝执行工具 {call.name}",
                error="rejected",
                data={"rejected": True},
            )
        args = dict(call.arguments)
        modified = resolution.get("modified_args")
        if modified is None:
            modified = (resolution.get("response") or {}).get("modified_args")
        if isinstance(modified, dict) and modified:
            args.update(modified)
        # 跳过 confirm 门禁，直接执行
        prev = ctx.access_level
        try:
            ctx.access_level = "auto_write"
            return self.tool_registry.execute(ctx, call.name, args)
        finally:
            ctx.access_level = prev

    def _execute(
        self,
        query: str,
        bus: EventBus,
        history: list[dict[str, Any]],
    ) -> AgentState:
        state = AgentState()
        max_iter = self._clamp_iterations()
        messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": self.config.system_prompt or self._default_system_prompt(),
            }
        ]
        messages.extend(history)
        messages.append({"role": "user", "content": query})
        ctx = self._tool_ctx(bus)

        try:
            self._prefetch_knowledge(query, state, bus, ctx, messages)
            for _ in range(max_iter):
                if state.is_complete or state.suspended:
                    break
                if state.current_round >= max_iter:
                    break
                outcome = self._run_iteration(state, messages, bus, ctx)
                if outcome == "break":
                    break
                state.current_round += 1
            if not state.is_complete and not state.suspended:
                if not state.final_answer:
                    state.final_answer = (
                        self._synthesize_from_tools(state)
                        or "已达到最大推理轮次，请缩小问题范围后重试。"
                    )
                bus.final_answer(state.final_answer, done=True)
                state.is_complete = True
        except ConfigError as exc:
            bus.error(str(exc))
            state.final_answer = str(exc)
            state.is_complete = True
        except Exception as exc:  # noqa: BLE001
            bus.error(str(exc))
            state.final_answer = state.final_answer or f"执行出错：{exc}"
            state.is_complete = True

        if not state.suspended:
            bus.complete(
                final_content=state.final_answer,
                agent_steps=[s.to_dict() for s in state.round_steps],
                knowledge_references=state.knowledge_refs,
            )
        return state

    def _clamp_iterations(self) -> int:
        n = int(self.config.max_iterations or 0)
        if n == 0:
            n = 5
        if n < 0:
            return 100
        return min(n, 100)

    def _default_system_prompt(self) -> str:
        tools = ", ".join(
            n
            for n in self.tool_registry.names()
            if n in set(effective_allowed_tools(self.config.allowed_tools))
        )
        return (
            "你是知识库助手。可用工具："
            f"{tools}。"
            "回答事实类问题必须先依据检索结果；没有检索依据时明确说知识库未找到，"
            "不要用通用常识编造。得到工具结果后用纯文本给出最终回答。"
        )

    def _should_force_knowledge_search(self) -> bool:
        if not self.knowledge_base_ids:
            return False
        allowed = set(effective_allowed_tools(self.config.allowed_tools))
        return "search_knowledge" in allowed and self.tool_registry.has("search_knowledge")

    @staticmethod
    def _already_searched(state: AgentState) -> bool:
        for step in state.round_steps:
            for tc in step.tool_calls:
                if tc.name == "search_knowledge":
                    return True
        return False

    def _prefetch_knowledge(
        self,
        query: str,
        state: AgentState,
        bus: EventBus,
        ctx: ToolContext,
        messages: list[dict[str, Any]],
    ) -> None:
        """有知识库时先检索，避免模型跳过工具直接用常识作答。"""
        if not self._should_force_knowledge_search():
            return
        tid = _call_id()
        args = {
            "query": query,
            "mode": "hybrid",
            "limit": int(self.config.embedding_top_k or 5) or 5,
            "knowledge_base_ids": list(self.knowledge_base_ids),
        }
        if self.knowledge_ids:
            args["knowledge_ids"] = list(self.knowledge_ids)
        bus.tool_call(tool_call_id=tid, tool_name="search_knowledge", arguments=args)
        result = self.tool_registry.execute(ctx, "search_knowledge", args)
        bus.tool_result(
            tool_call_id=tid,
            tool_name="search_knowledge",
            output=result.output or result.error or "",
            success=bool(result.success),
            error=result.error or "",
            pending=False,
        )
        step = AgentStep(iteration=state.current_round, thought="先检索知识库")
        step.tool_calls.append(
            ToolCall(id=tid, name="search_knowledge", args=args, result=result)
        )
        state.round_steps.append(step)
        if result.success and isinstance(result.data, dict):
            hits = result.data.get("hits") or []
            if isinstance(hits, list):
                state.knowledge_refs.extend(hits[:10])
        messages.append(
            {
                "role": "assistant",
                "content": "先检索知识库",
                "tool_calls": [
                    {
                        "id": tid,
                        "type": "function",
                        "function": {
                            "name": "search_knowledge",
                            "arguments": json.dumps(args, ensure_ascii=False),
                        },
                    }
                ],
            }
        )
        messages.append(
            {
                "role": "tool",
                "tool_call_id": tid,
                "content": result.output or result.error or "",
            }
        )
        # 对齐官方 INTO_CHAT_MESSAGE：把检索结果写进对话，防止模型抛开工具结果用常识作答
        messages.append(
            {
                "role": "system",
                "content": self._format_retrieval_context(state.knowledge_refs),
            }
        )
        state.current_round += 1

    @staticmethod
    def _format_retrieval_context(refs: list[Any]) -> str:
        if not refs:
            return (
                "【知识库检索结果】无命中。请明确告诉用户知识库中没有找到相关内容，"
                "禁止用通用常识编造职责、流程或制度条文。"
            )
        parts = [
            "【知识库检索结果——必须据此回答；不得使用资料之外的常识补全】",
            "",
        ]
        for i, h in enumerate(refs[:10], 1):
            if not isinstance(h, dict):
                continue
            title = h.get("knowledge_title") or h.get("knowledge_filename") or "文档"
            parts.append(f"[{i}] {title}\n{h.get('content') or ''}")
        parts.append("")
        parts.append("若资料不足以回答，请说明知识库依据不足，不要编造。")
        return "\n".join(parts)

    def _grounded_answer_from_refs(self, query: str, refs: list[Any]) -> str:
        """有检索依据时，按 KnowledgeQA 方式再生成，避免自由发挥。"""
        from weknora.agent.quick_answer import _build_prompt, _extractive_answer, _resolve_chat

        hit_dicts = [h for h in refs if isinstance(h, dict)]
        if not hit_dicts:
            return f"知识库中未检索到与「{query}」相关的内容。"
        chat = _resolve_chat(self.session, self.config.resolved_model_id())
        if chat is None:
            return _extractive_answer(query, hit_dicts)
        messages = _build_prompt(query, hit_dicts, self.config.system_prompt or "")
        try:
            resp = chat.chat(
                messages,
                temperature=self.config.temperature,
                max_tokens=self.config.max_completion_tokens or None,
            )
            answer = (
                ((resp.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            ).strip()
            return answer or _extractive_answer(query, hit_dicts)
        except Exception:
            return _extractive_answer(query, hit_dicts)

    def _run_iteration(
        self,
        state: AgentState,
        messages: list[dict[str, Any]],
        bus: EventBus,
        ctx: ToolContext,
    ) -> str:
        response = self._call_llm(messages)
        content = str(response.get("content") or "")
        tool_calls = list(response.get("tool_calls") or [])

        if content and tool_calls:
            bus.thought(content, event_id=f"thought-{state.current_round}", done=True)
        elif content and not tool_calls:
            # 仍有知识库却从未检索过时，拦截直接作答，先强制检索一轮
            if self._should_force_knowledge_search() and not self._already_searched(state):
                self._prefetch_knowledge(self._query or content, state, bus, ctx, messages)
                return "next"
            # 已检索：用资料再生成，堵住「跳过工具结果直接用常识答」
            if self._should_force_knowledge_search() and self._already_searched(state):
                grounded = self._grounded_answer_from_refs(
                    self._query or "", state.knowledge_refs
                )
                if grounded:
                    content = grounded
            bus.final_answer(content, done=False)
            state.final_answer = content
            state.is_complete = True
            state.round_steps.append(AgentStep(iteration=state.current_round))
            bus.final_answer("", done=True)
            return "break"
        elif not content and not tool_calls:
            state.final_answer = "暂时无法生成回答，请换个问法再试。"
            bus.final_answer(state.final_answer, done=True)
            state.is_complete = True
            return "break"

        step = AgentStep(iteration=state.current_round, thought=content)
        normalized: list[dict[str, Any]] = []
        for tc in tool_calls:
            tid = tc.get("id") or _call_id()
            name = tc.get("name") or (tc.get("function") or {}).get("name") or ""
            args = tc.get("arguments")
            if args is None:
                raw = (tc.get("function") or {}).get("arguments") or "{}"
                try:
                    args = json.loads(raw) if isinstance(raw, str) else (raw or {})
                except json.JSONDecodeError:
                    args = {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            normalized.append({"id": tid, "name": name, "arguments": args or {}})
            bus.tool_call(tool_call_id=tid, tool_name=name, arguments=args or {})

        asst_tc = []
        observe = []
        done_results: list[dict[str, Any]] = []
        pending_calls = [
            PendingCall(id=c["id"], name=c["name"], arguments=dict(c["arguments"]))
            for c in normalized
        ]

        for idx, c in enumerate(normalized):
            args = dict(c["arguments"])
            if c["name"] == "ask_user":
                args["tool_call_id"] = c["id"]
            # 把 tool_call_id 传给审批卡片
            if c["name"] in WRITE_TOOLS:
                args["_tool_call_id"] = c["id"]
            try:
                result = self.tool_registry.execute(ctx, c["name"], args)
            except ConfigError:
                raise

            # 写工具审批时带上 tool_call_id
            if _is_pending_result(result) and isinstance(result.data, dict):
                if not result.data.get("tool_call_id"):
                    result.data["tool_call_id"] = c["id"]

            pending = _is_pending_result(result)
            bus.tool_result(
                tool_call_id=c["id"],
                tool_name=c["name"],
                output=result.output or result.error or "",
                success=bool(result.success),
                error=result.error or "",
                pending=pending,
            )
            step.tool_calls.append(
                ToolCall(id=c["id"], name=c["name"], args=args, result=result)
            )
            if c["name"] == "search_knowledge" and result.success and isinstance(result.data, dict):
                hits = result.data.get("hits") or []
                if isinstance(hits, list):
                    state.knowledge_refs.extend(hits[:10])

            asst_tc.append(
                {
                    "id": c["id"],
                    "type": "function",
                    "function": {
                        "name": c["name"],
                        "arguments": json.dumps(c["arguments"], ensure_ascii=False),
                    },
                }
            )

            if pending:
                self._suspend_from_partial(
                    state=state,
                    bus=bus,
                    messages=messages,
                    step=step,
                    pending_calls=pending_calls,
                    blocked_index=idx,
                    done_results=done_results,
                    result=result,
                    thought=content,
                    asst_tc=asst_tc,
                    observe=observe,
                )
                return "break"

            done_results.append(result.to_dict())
            observe.append(
                {
                    "role": "tool",
                    "tool_call_id": c["id"],
                    "content": result.output or result.error or "",
                }
            )

        state.round_steps.append(step)
        messages.append(
            {"role": "assistant", "content": content or None, "tool_calls": asst_tc}
        )
        messages.extend(observe)
        return "next"

    def _suspend_from_partial(
        self,
        *,
        state: AgentState,
        bus: EventBus,
        messages: list[dict[str, Any]],
        step: AgentStep,
        pending_calls: list[PendingCall],
        blocked_index: int,
        done_results: list[dict[str, Any]],
        result: ToolResult,
        thought: str,
        asst_tc: list[dict[str, Any]],
        observe: list[dict[str, Any]],
    ) -> None:
        data = result.data if isinstance(result.data, dict) else {}
        pending_id = str(data.get("pending_id") or "")
        tool_call_id = str(
            data.get("tool_call_id")
            or (pending_calls[blocked_index].id if pending_calls else "")
        )
        tool_name = pending_calls[blocked_index].name if pending_calls else ""
        kind = "tool_approval" if data.get("requires_approval") or tool_name in WRITE_TOOLS else "ask_user"
        if data.get("kind"):
            kind = str(data["kind"])

        # 消息截止到本轮 assistant（含全部 tool_calls），不含阻塞工具结果
        snap_messages = [dict(m) for m in messages]
        snap_messages.append(
            {"role": "assistant", "content": thought or None, "tool_calls": list(asst_tc)}
        )
        # 已完成工具的 observe 先写入，阻塞点留给 resume
        snap_messages.extend(list(observe))

        snapshot = RunSnapshot(
            query=self._query,
            messages=snap_messages,
            completed_steps=steps_to_dicts(state.round_steps),
            knowledge_refs=list(state.knowledge_refs),
            current_round=state.current_round,
            pending_calls=list(pending_calls),
            blocked_index=blocked_index,
            pending_id=pending_id,
            tool_call_id=tool_call_id,
            tool_name=tool_name,
            kind=kind,
            assistant_message_id=self._assistant_message_id,
            session_id=self.session_id,
            request_id=self._req_id,
            config=self.config.to_dict(),
            knowledge_base_ids=list(self.knowledge_base_ids),
            knowledge_ids=list(self.knowledge_ids),
            thought=thought,
            done_results=list(done_results),
        )
        get_checkpoint_store().save(snapshot)

        # 同步 pending 行上的快照指针
        if pending_id:
            row = self.pending_map.get(pending_id) or {}
            row.update(
                {
                    "pending_id": pending_id,
                    "status": "pending",
                    "kind": kind,
                    "tool_call_id": tool_call_id,
                    "tool_name": tool_name,
                    "assistant_message_id": self._assistant_message_id,
                    "session_id": self.session_id,
                    "has_snapshot": True,
                }
            )
            self.pending_map[pending_id] = row
            store = self._prompt_store
            if store is not None and hasattr(store, "create"):
                existing = store.get(pending_id) if hasattr(store, "get") else None
                if existing is None:
                    store.create(row)
                else:
                    existing.update(row)

        state.suspended = True
        state.pending_prompt_id = pending_id
        if kind == "tool_approval":
            state.pending_action_id = pending_id
        state.round_steps.append(step)
        bus.run_suspended(pending_id=pending_id)

    def _normalize_llm_raw(self, raw: dict[str, Any]) -> dict[str, Any]:
        if "choices" in raw:
            choice = (raw.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            content = str(msg.get("content") or "")
            tool_calls = []
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function") or {}
                args = fn.get("arguments") or "{}"
                if isinstance(args, str):
                    try:
                        args = json.loads(args) if args.strip() else {}
                    except json.JSONDecodeError:
                        args = {"raw": args}
                tool_calls.append(
                    {
                        "id": tc.get("id") or _call_id(),
                        "name": fn.get("name") or "",
                        "arguments": args or {},
                    }
                )
            finish = choice.get("finish_reason") or "stop"
        else:
            content = str(raw.get("content") or "")
            tool_calls = list(raw.get("tool_calls") or [])
            finish = str(raw.get("finish_reason") or "stop")

        if not tool_calls and content:
            thought, parsed = _parse_text_protocol(content)
            if parsed:
                return {
                    "content": thought,
                    "tool_calls": parsed,
                    "finish_reason": "tool_calls",
                }
            if thought != content or _FINAL_RE.search(content or ""):
                return {
                    "content": thought or content,
                    "tool_calls": [],
                    "finish_reason": "stop",
                }

        normalized = []
        for tc in tool_calls:
            args = tc.get("arguments")
            if isinstance(args, str):
                try:
                    args = json.loads(args) if args.strip() else {}
                except json.JSONDecodeError:
                    args = {"raw": args}
            normalized.append(
                {
                    "id": tc.get("id") or _call_id(),
                    "name": tc.get("name") or "",
                    "arguments": args or {},
                }
            )
        return {"content": content, "tool_calls": normalized, "finish_reason": finish}

    def _call_llm(self, messages: list[dict[str, Any]]) -> dict[str, Any]:
        allowed = set(effective_allowed_tools(self.config.allowed_tools))
        tool_names = [n for n in self.tool_registry.names() if n in allowed]
        tools = self.tool_registry.function_definitions() if tool_names else []
        if self.chat_fn is not None:
            return self._normalize_llm_raw(self.chat_fn(messages=messages, tools=tools))

        client = self.chat_model
        if client is None and self.session is not None:
            try:
                client = _resolve_chat(self.session, self.config.resolved_model_id())
                self.chat_model = client
            except Exception:
                client = None
        if client is not None:
            try:
                raw = client.chat(messages, temperature=self.config.temperature)
                return self._normalize_llm_raw(raw)
            except Exception:
                pass
        return self._extractive_fallback(messages)

    def _extractive_fallback(self, messages: list[dict[str, Any]]) -> dict[str, Any]:
        tool_outputs = [m for m in messages if m.get("role") == "tool"]
        if tool_outputs:
            chunks = [str(m.get("content") or "")[:800] for m in tool_outputs[-3:]]
            return {
                "content": "根据工具结果：\n" + "\n".join(chunks),
                "tool_calls": [],
                "finish_reason": "stop",
            }
        user_q = ""
        for m in reversed(messages):
            if m.get("role") == "user":
                user_q = str(m.get("content") or "")
                break
        allowed = set(effective_allowed_tools(self.config.allowed_tools))
        if "search_knowledge" in allowed and self.tool_registry.has("search_knowledge"):
            return {
                "content": f"需要检索：{user_q}",
                "tool_calls": [
                    {
                        "id": _call_id(),
                        "name": "search_knowledge",
                        "arguments": {"query": user_q, "mode": "hybrid", "limit": 5},
                    }
                ],
                "finish_reason": "tool_calls",
            }
        return {
            "content": f"未配置对话模型，且无可用检索工具。问题：{user_q}",
            "tool_calls": [],
            "finish_reason": "stop",
        }

    def _synthesize_from_tools(self, state: AgentState) -> str:
        parts = []
        for step in state.round_steps:
            for tc in step.tool_calls:
                if tc.name == "search_knowledge" and tc.result and tc.result.output:
                    parts.append(tc.result.output[:1200])
        if not parts:
            return ""
        return "根据检索结果整理：\n" + "\n".join(parts)
