"""Wiki 工具实现（优先 slug，仍兼容 title/page_id）。"""

from __future__ import annotations

import json
from typing import Any

from ragbase.agent.types import ToolResult
from ragbase.services.wiki import WikiService


def _svc(ctx) -> WikiService:
    if ctx.session is None:
        raise ValueError("no session")
    return WikiService(ctx.session)


def _kb(ctx, args: dict[str, Any]) -> str:
    return str(
        args.get("knowledge_base_id")
        or (ctx.knowledge_base_ids[0] if ctx.knowledge_base_ids else "")
        or ""
    )


def wiki_search(ctx, args: dict[str, Any]) -> ToolResult:
    try:
        rows = _svc(ctx).Search(
            str(args.get("query") or args.get("q") or ""),
            knowledge_base_id=_kb(ctx, args),
            limit=int(args.get("limit") or 20),
        )
    except Exception as exc:  # noqa: BLE001
        return ToolResult(success=False, error=str(exc), output=str(exc))
    return ToolResult(success=True, output=json.dumps(rows, ensure_ascii=False), data={"results": rows})


def wiki_read_page(ctx, args: dict[str, Any]) -> ToolResult:
    try:
        page = _svc(ctx).ReadPage(
            page_id=str(args.get("page_id") or args.get("id") or ""),
            title=str(args.get("title") or ""),
            slug=str(args.get("slug") or ""),
            knowledge_base_id=_kb(ctx, args),
        )
    except Exception as exc:  # noqa: BLE001
        return ToolResult(success=False, error=str(exc), output=str(exc))
    return ToolResult(success=True, output=page.get("content") or "", data=page)


def wiki_write_page(ctx, args: dict[str, Any]) -> ToolResult:
    try:
        aliases = args.get("aliases")
        page = _svc(ctx).WritePage(
            title=str(args.get("title") or ""),
            content=str(args.get("content") or args.get("body") or ""),
            knowledge_base_id=_kb(ctx, args),
            page_id=str(args.get("page_id") or ""),
            slug=str(args.get("slug") or ""),
            page_type=str(args.get("page_type") or ""),
            summary=str(args.get("summary") or ""),
            aliases=list(aliases) if isinstance(aliases, list) else None,
            edit_source="agent",
        )
    except Exception as exc:  # noqa: BLE001
        return ToolResult(success=False, error=str(exc), output=str(exc))
    label = page.get("slug") or page.get("title") or page.get("id")
    return ToolResult(success=True, output=f"已写入页面 {label}", data=page)


def wiki_replace_text(ctx, args: dict[str, Any]) -> ToolResult:
    try:
        page = _svc(ctx).ReplaceText(
            page_id=str(args.get("page_id") or ""),
            title=str(args.get("title") or ""),
            slug=str(args.get("slug") or ""),
            knowledge_base_id=_kb(ctx, args),
            old_text=str(args.get("old_text") or args.get("old") or ""),
            new_text=str(args.get("new_text") or args.get("new") or ""),
        )
    except Exception as exc:  # noqa: BLE001
        return ToolResult(success=False, error=str(exc), output=str(exc))
    return ToolResult(success=True, output="已替换文本", data=page)


def wiki_rename_page(ctx, args: dict[str, Any]) -> ToolResult:
    try:
        page = _svc(ctx).RenamePage(
            page_id=str(args.get("page_id") or ""),
            title=str(args.get("title") or ""),
            slug=str(args.get("slug") or ""),
            new_title=args.get("new_title"),
            new_slug=str(args.get("new_slug") or ""),
            knowledge_base_id=_kb(ctx, args),
        )
    except Exception as exc:  # noqa: BLE001
        return ToolResult(success=False, error=str(exc), output=str(exc))
    label = page.get("slug") or page.get("title")
    return ToolResult(success=True, output=f"已重命名为 {label}", data=page)


def wiki_delete_page(ctx, args: dict[str, Any]) -> ToolResult:
    try:
        page = _svc(ctx).DeletePage(
            page_id=str(args.get("page_id") or ""),
            title=str(args.get("title") or ""),
            slug=str(args.get("slug") or ""),
            knowledge_base_id=_kb(ctx, args),
        )
    except Exception as exc:  # noqa: BLE001
        return ToolResult(success=False, error=str(exc), output=str(exc))
    return ToolResult(success=True, output=f"已删除页面 {page.get('title') or page.get('slug')}", data=page)


def wiki_flag_issue(ctx, args: dict[str, Any]) -> ToolResult:
    try:
        issue = _svc(ctx).FlagIssue(
            page_id=str(args.get("page_id") or ""),
            title=str(args.get("title") or ""),
            slug=str(args.get("slug") or ""),
            knowledge_base_id=_kb(ctx, args),
            summary=str(args.get("summary") or args.get("issue") or ""),
            detail=str(args.get("detail") or ""),
            description=str(args.get("description") or ""),
            issue_type=str(args.get("issue_type") or "general"),
            reported_by="agent",
            suspected_knowledge_ids=list(args.get("suspected_knowledge_ids") or [])
            if isinstance(args.get("suspected_knowledge_ids"), list)
            else None,
        )
    except Exception as exc:  # noqa: BLE001
        return ToolResult(success=False, error=str(exc), output=str(exc))
    return ToolResult(success=True, output=f"已标记问题 {issue['id']}", data=issue)


def wiki_read_issue(ctx, args: dict[str, Any]) -> ToolResult:
    try:
        issue = _svc(ctx).ReadIssue(str(args.get("issue_id") or args.get("id") or ""))
    except Exception as exc:  # noqa: BLE001
        return ToolResult(success=False, error=str(exc), output=str(exc))
    return ToolResult(success=True, output=json.dumps(issue, ensure_ascii=False), data=issue)


def wiki_update_issue(ctx, args: dict[str, Any]) -> ToolResult:
    try:
        issue = _svc(ctx).UpdateIssue(
            str(args.get("issue_id") or args.get("id") or ""),
            status=str(args.get("status") or ""),
            detail=str(args.get("detail") or ""),
            description=str(args.get("description") or ""),
        )
    except Exception as exc:  # noqa: BLE001
        return ToolResult(success=False, error=str(exc), output=str(exc))
    return ToolResult(success=True, output=f"已更新问题 {issue['id']}", data=issue)


WIKI_HANDLERS = {
    "wiki_search": wiki_search,
    "wiki_read_page": wiki_read_page,
    "wiki_write_page": wiki_write_page,
    "wiki_replace_text": wiki_replace_text,
    "wiki_rename_page": wiki_rename_page,
    "wiki_delete_page": wiki_delete_page,
    "wiki_flag_issue": wiki_flag_issue,
    "wiki_read_issue": wiki_read_issue,
    "wiki_update_issue": wiki_update_issue,
}
