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


def spawn_agent(ctx, args: dict[str, Any]) -> ToolResult:
    rt = get_collaboration_runtime()
    return rt.spawn(
        group_id=_group_id(ctx),
        name=str(args.get("name") or args.get("task_name") or f"task_{new_id()[:6]}"),
        query=str(args.get("query") or args.get("task") or args.get("prompt") or ""),
        agent_id=str(args.get("agent_id") or ""),
        parent_session_id=ctx.session_id or "",
        runner=_child_runner(ctx, None),
        emit_status=_emit(ctx),
    )


def list_agents(ctx, args: dict[str, Any]) -> ToolResult:
    _ = args
    return get_collaboration_runtime().list_agents(group_id=_group_id(ctx))


def wait_agent(ctx, args: dict[str, Any]) -> ToolResult:
    return get_collaboration_runtime().wait_agent(
        group_id=_group_id(ctx),
        task_id=str(args.get("task_id") or args.get("id") or ""),
        name=str(args.get("name") or ""),
        timeout=float(args.get("timeout") or 30),
        emit_status=_emit(ctx),
    )


def send_message(ctx, args: dict[str, Any]) -> ToolResult:
    return get_collaboration_runtime().send_message(
        group_id=_group_id(ctx),
        message=str(args.get("message") or args.get("content") or args.get("query") or ""),
        task_id=str(args.get("task_id") or args.get("id") or ""),
        name=str(args.get("name") or ""),
    )


def followup_task(ctx, args: dict[str, Any]) -> ToolResult:
    return get_collaboration_runtime().followup_task(
        group_id=_group_id(ctx),
        query=str(args.get("query") or args.get("task") or args.get("message") or ""),
        task_id=str(args.get("task_id") or args.get("id") or ""),
        name=str(args.get("name") or ""),
        runner=_child_runner(ctx, None),
        emit_status=_emit(ctx),
    )


def interrupt_agent(ctx, args: dict[str, Any]) -> ToolResult:
    return get_collaboration_runtime().interrupt_agent(
        group_id=_group_id(ctx),
        task_id=str(args.get("task_id") or args.get("id") or ""),
        name=str(args.get("name") or ""),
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
