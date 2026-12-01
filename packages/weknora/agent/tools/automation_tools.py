"""助手可调用的自动化操作（对齐 Go handler x-agent automation.*）。"""

from __future__ import annotations

from typing import Any

from weknora.agent.tools.registry import ToolContext
from weknora.agent.types import ToolResult
from weknora.services.automation import AutomationError, AutomationService


def _svc(ctx: ToolContext) -> AutomationService:
    if ctx.session is None:
        raise ValueError("no session")
    return AutomationService(ctx.session)


def automation_list(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    data = _svc(ctx).List()
    lines = [
        f"- {a['name']} ({'on' if a['enabled'] else 'paused'}) next={a.get('next_run_at') or '-'}"
        for a in data
    ]
    return ToolResult(success=True, output="\n".join(lines) or "(no automations)", data={"items": data})


def automation_get(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    aid = str(args.get("automation_id") or args.get("id") or "")
    if not aid:
        return ToolResult(success=False, error="automation_id required")
    try:
        data = _svc(ctx).Get(aid)
    except AutomationError as exc:
        return ToolResult(success=False, error=str(exc))
    return ToolResult(success=True, output=str(data), data=data)


def automation_create(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    try:
        data = _svc(ctx).Create(args)
        if hasattr(ctx.session, "commit"):
            ctx.session.commit()
    except AutomationError as exc:
        return ToolResult(success=False, error=str(exc))
    return ToolResult(success=True, output=f"created {data['id']}", data=data)


def automation_update(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    aid = str(args.get("automation_id") or args.get("id") or "")
    if not aid:
        return ToolResult(success=False, error="automation_id required")
    body = {k: v for k, v in args.items() if k not in {"automation_id", "id"}}
    try:
        data = _svc(ctx).Update(aid, body)
        if hasattr(ctx.session, "commit"):
            ctx.session.commit()
    except AutomationError as exc:
        return ToolResult(success=False, error=str(exc))
    return ToolResult(success=True, output=f"updated {aid}", data=data)


def automation_delete(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    aid = str(args.get("automation_id") or args.get("id") or "")
    if not aid:
        return ToolResult(success=False, error="automation_id required")
    try:
        _svc(ctx).Delete(aid)
        if hasattr(ctx.session, "commit"):
            ctx.session.commit()
    except AutomationError as exc:
        return ToolResult(success=False, error=str(exc))
    return ToolResult(success=True, output=f"deleted {aid}")


def automation_pause(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    aid = str(args.get("automation_id") or args.get("id") or "")
    try:
        data = _svc(ctx).Pause(aid)
        if hasattr(ctx.session, "commit"):
            ctx.session.commit()
    except AutomationError as exc:
        return ToolResult(success=False, error=str(exc))
    return ToolResult(success=True, output=f"paused {aid}", data=data)


def automation_resume(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    aid = str(args.get("automation_id") or args.get("id") or "")
    try:
        data = _svc(ctx).Resume(aid)
        if hasattr(ctx.session, "commit"):
            ctx.session.commit()
    except AutomationError as exc:
        return ToolResult(success=False, error=str(exc))
    return ToolResult(success=True, output=f"resumed {aid}", data=data)


def automation_run_now(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    aid = str(args.get("automation_id") or args.get("id") or "")
    try:
        data = _svc(ctx).RunNow(aid)
        if hasattr(ctx.session, "commit"):
            ctx.session.commit()
    except AutomationError as exc:
        return ToolResult(success=False, error=str(exc))
    return ToolResult(success=True, output=f"run {data.get('status')}", data=data)


def automation_list_runs(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    aid = str(args.get("automation_id") or args.get("id") or "")
    page = int(args.get("page") or 1)
    try:
        data, total = _svc(ctx).ListRuns(aid, page=page, page_size=int(args.get("page_size") or 20))
    except AutomationError as exc:
        return ToolResult(success=False, error=str(exc))
    return ToolResult(success=True, output=f"{total} runs", data={"items": data, "total": total})


def automation_validate_trigger(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    trigger = args.get("trigger") or args
    try:
        times = _svc(ctx).ValidateTrigger(trigger if isinstance(trigger, dict) else {}, 3)
    except AutomationError as exc:
        return ToolResult(success=False, error=str(exc))
    return ToolResult(success=True, output="\n".join(times), data={"next_runs": times})


AUTOMATION_HANDLERS = {
    "automation.list": automation_list,
    "automation.get": automation_get,
    "automation.create": automation_create,
    "automation.update": automation_update,
    "automation.delete": automation_delete,
    "automation.pause": automation_pause,
    "automation.resume": automation_resume,
    "automation.run_now": automation_run_now,
    "automation.list_runs": automation_list_runs,
    "automation.validate_trigger": automation_validate_trigger,
}
