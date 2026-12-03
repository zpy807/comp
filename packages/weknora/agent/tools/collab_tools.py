"""多 Agent 协作工具。"""

from __future__ import annotations

from typing import Any

from weknora.agent.collaboration import get_collaboration_runtime
from weknora.agent.types import CustomAgentConfig, ToolResult
from weknora.services.util import new_id


def _group_id(ctx) -> str:
    if getattr(ctx, "group_id", ""):
        return ctx.group_id
    # 按会话固定一个协作组
    gid = f"group-{ctx.session_id or 'default'}"
    ctx.group_id = gid
    return gid


def _emit(ctx):
    bus = getattr(ctx, "event_bus", None)
    if bus is None:
        return None

    def emit_status(payload: dict[str, Any]) -> None:
        bus.collaboration_status(payload)

    return emit_status


def _child_runner(ctx, task):
    """有引擎上下文时，用精简 AgentEngine 跑子任务。"""
    engine = getattr(ctx, "engine", None)
    if engine is None:
        return None

    def runner(child):
        from weknora.agent.engine import AgentEngine

        child_engine = AgentEngine(
            session=ctx.session,
            knowledge=ctx.knowledge,
            chunks=ctx.chunks,
            retrieve=ctx.retrieve,
            config=CustomAgentConfig.from_dict(
                {
                    "agent_mode": "smart-reasoning",
                    "access_level": "auto_write",
                    "allowed_tools": ["thinking", "todo_write"],
                    "max_iterations": 2,
                }
            ),
            session_id=child.session_id,
            messages_by_session=ctx.messages_by_session or {},
            chat_fn=getattr(engine, "chat_fn", None),
        )
        # 若父级有 chat_fn，让子任务快速结束
        if child_engine.chat_fn is None:

            def _chat(*, messages, tools=None):
                return {
                    "content": f"子任务完成：{child.query}",
                    "tool_calls": [],
                    "finish_reason": "stop",
                }

            child_engine.chat_fn = _chat
        state = child_engine.Execute(child.query)
        return state.final_answer or "done"

    return runner


def _timeout_seconds(args: dict[str, Any]) -> float:
    """对照官方 timeout_ms：默认 30000，范围 1000–60000。"""
    if "timeout_ms" in args and args.get("timeout_ms") is not None:
        ms = int(args.get("timeout_ms"))
        if ms < 1000 or ms > 60000:
            raise ValueError("timeout_ms must be between 1000 and 60000")
        return ms / 1000.0
    if args.get("timeout") is not None:
        return float(args.get("timeout"))
    return 30.0


def spawn_agent(ctx, args: dict[str, Any]) -> ToolResult:
    rt = get_collaboration_runtime()
    name = str(args.get("task_name") or args.get("name") or "").strip()
    if not name:
        name = f"task_{new_id()[:6]}"
    message = str(
        args.get("message")
        or args.get("query")
        or args.get("task")
        or args.get("prompt")
        or ""
    )
    return rt.spawn(
        group_id=_group_id(ctx),
        name=name,
        query=message,
        agent_id=str(args.get("agent_id") or ""),
        parent_session_id=ctx.session_id or "",
        runner=_child_runner(ctx, None),
        emit_status=_emit(ctx),
    )


def list_agents(ctx, args: dict[str, Any]) -> ToolResult:
    _ = args
    return get_collaboration_runtime().list_agents(group_id=_group_id(ctx))


def _binding(ctx):
    from weknora.agent.collaboration.binding import Binding

    existing = getattr(ctx, "collaboration_binding", None)
    if existing is not None:
        return existing
    b = Binding(
        get_collaboration_runtime(),
        _group_id(ctx),
        child_task_id=str(getattr(ctx, "child_task_id", "") or ""),
        HasInput=getattr(ctx, "collaboration_has_input", None),
    )
    ctx.collaboration_binding = b
    return b


def wait_agent(ctx, args: dict[str, Any]) -> ToolResult:
    try:
        timeout = _timeout_seconds(args)
    except ValueError as exc:
        return ToolResult(success=False, error=str(exc), output=str(exc))
    return get_collaboration_runtime().wait_agent(
        group_id=_group_id(ctx),
        task_id=str(args.get("task_id") or args.get("id") or ""),
        name=str(args.get("name") or args.get("task_name") or ""),
        timeout=timeout,
        emit_status=_emit(ctx),
        binding=_binding(ctx),
        has_input=getattr(ctx, "collaboration_has_input", None),
    )


def send_message(ctx, args: dict[str, Any]) -> ToolResult:
    return get_collaboration_runtime().send_message(
        group_id=_group_id(ctx),
        message=str(args.get("message") or args.get("content") or args.get("query") or ""),
        task_id=str(args.get("task_id") or args.get("id") or ""),
        name=str(args.get("name") or args.get("task_name") or ""),
        target=str(args.get("target") or ""),
        child_task_id=str(getattr(ctx, "child_task_id", "") or ""),
        request_key=str(
            args.get("request_key")
            or getattr(ctx, "tool_call_id", "")
            or ""
        ),
    )


def followup_task(ctx, args: dict[str, Any]) -> ToolResult:
    return get_collaboration_runtime().followup_task(
        group_id=_group_id(ctx),
        query=str(args.get("message") or args.get("query") or args.get("task") or ""),
        task_id=str(args.get("task_id") or args.get("id") or ""),
        name=str(args.get("name") or args.get("task_name") or ""),
        target=str(args.get("target") or ""),
        runner=_child_runner(ctx, None),
        emit_status=_emit(ctx),
    )


def interrupt_agent(ctx, args: dict[str, Any]) -> ToolResult:
    return get_collaboration_runtime().interrupt_agent(
        group_id=_group_id(ctx),
        task_id=str(args.get("task_id") or args.get("id") or ""),
        name=str(args.get("name") or args.get("task_name") or ""),
        target=str(args.get("target") or ""),
        emit_status=_emit(ctx),
    )


COLLAB_HANDLERS = {
    "spawn_agent": spawn_agent,
    "list_agents": list_agents,
    "wait_agent": wait_agent,
    "send_message": send_message,
    "followup_task": followup_task,
    "interrupt_agent": interrupt_agent,
}
