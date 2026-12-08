"""search_memory 工具：按需检索长期记忆。"""

from __future__ import annotations

from typing import Any

from ragbase.agent.tools.registry import ToolContext
from ragbase.agent.types import ToolResult
from ragbase.services.memory import MemoryService


def search_memory(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    query = str(args.get("query") or args.get("q") or "").strip()
    if not query:
        return ToolResult(success=False, error="query required", output="")
    limit = args.get("limit")
    try:
        lim = int(limit) if limit is not None else None
    except (TypeError, ValueError):
        lim = None
    session = getattr(ctx, "session", None)
    if session is None:
        return ToolResult(success=False, error="no session", output="")
    svc = MemoryService(session)
    items = svc.Search(query, limit=lim)
    lines = [f"- [{i.get('kind')}] {i.get('content')}" for i in items]
    text = "\n".join(lines) if lines else "(no matching memories)"
    return ToolResult(success=True, output=text, data={"items": items, "count": len(items)})
