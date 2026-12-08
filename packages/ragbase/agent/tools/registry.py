"""工具注册表：Handler(ToolContext, args) → ToolResult。"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any, Callable

from ragbase.agent.errors import ConfigError
from ragbase.agent.scope import scope_a_tool_error
from ragbase.agent.tools.stubs import stub_tool_names
from ragbase.agent.types import (
    ACCESS_AUTO_WRITE,
    ACCESS_CONFIRM,
    ACCESS_READ_ONLY,
    ToolResult,
    effective_allowed_tools,
    normalize_tool_name,
)
from ragbase.services.util import new_id
from ragbase.store.db import RagbaseAuditLog, RagbasePendingAction
from ragbase.types.models import SearchParams

WRITE_TOOLS = frozenset(
    {
        "propose_reparse",
        "propose_chunk_edit",
        "wiki_write_page",
        "wiki_replace_text",
        "wiki_rename_page",
        "wiki_delete_page",
        "wiki_update_issue",
        "write_sandbox_file",
        "edit_sandbox_file",
        "shell_exec",
        "shell_exec_async",
    }
)


@dataclass
class ToolContext:
    session: Any = None
    knowledge: Any = None
    chunks: Any = None
    retrieve: Any = None
    access_level: str = ACCESS_AUTO_WRITE
    knowledge_base_ids: list[str] = field(default_factory=list)
    knowledge_ids: list[str] = field(default_factory=list)
    session_id: str = ""
    messages_by_session: dict[str, list[dict[str, Any]]] | None = None
    proposed_by: str = "agent"
    emit_prompt: Callable[[dict[str, Any]], None] | None = None
    emit_approval: Callable[[dict[str, Any]], None] | None = None
    pending_store: dict[str, dict[str, Any]] | None = None
    engine: Any = None
    event_bus: Any = None
    file_store: Any = None
    group_id: str = ""
    child_task_id: str = ""
    tool_call_id: str = ""


Handler = Callable[[ToolContext, dict[str, Any]], ToolResult]


class ToolRegistry:
    def __init__(self) -> None:
        self._handlers: dict[str, Handler] = {}
        self._allowed: set[str] = set()

    def register(self, name: str, handler: Handler, *, allowed: bool = True) -> None:
        self._handlers[name] = handler
        if allowed:
            self._allowed.add(name)

    def has(self, name: str) -> bool:
        return normalize_tool_name(name) in self._handlers

    def names(self) -> list[str]:
        return sorted(self._allowed)

    def function_definitions(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": n,
                    "description": n,
                    "parameters": {"type": "object", "properties": {}},
                },
            }
            for n in self.names()
        ]

    def execute(self, ctx: ToolContext, name: str, args: dict[str, Any] | None = None) -> ToolResult:
        tool = normalize_tool_name(name)
        args = dict(args or {})
        # Scope A 外能力：无论是否在白名单，执行都必须抛 ConfigError，不能假装成功
        if tool in stub_tool_names():
            raise scope_a_tool_error(tool)
        if tool.startswith("mcp_"):
            raise scope_a_tool_error(tool)
        if tool not in self._allowed:
            return ToolResult(
                success=False,
                error=f"工具 {tool} 不在 allowed_tools 中",
                output=f"工具 {tool} 未授权",
            )
        handler = self._handlers.get(tool)
        if handler is None:
            raise ConfigError(f"未知工具: {tool}")

        if tool in WRITE_TOOLS:
            level = (ctx.access_level or ACCESS_AUTO_WRITE).strip() or ACCESS_AUTO_WRITE
            if level == ACCESS_READ_ONLY:
                return ToolResult(
                    success=False,
                    error="当前 access_level=read_only，禁止执行写工具",
                    output="写操作被拒绝：只读模式",
                )
            if level == ACCESS_CONFIRM:
                return _create_pending_write(ctx, tool, args)

        try:
            return handler(ctx, args)
        except ConfigError:
            raise
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=str(exc), output=str(exc))

    def execute_many(
        self,
        ctx: ToolContext,
        calls: list[tuple[str, str, dict[str, Any]]],
        *,
        parallel_readonly: bool = True,
    ) -> list[tuple[str, ToolResult]]:
        if not calls:
            return []
        if not parallel_readonly or len(calls) == 1:
            return [(cid, self.execute(ctx, name, args)) for cid, name, args in calls]

        results: dict[str, ToolResult] = {}
        parallel: list[tuple[str, str, dict[str, Any]]] = []
        serial: list[tuple[str, str, dict[str, Any]]] = []
        for item in calls:
            _cid, name, _args = item
            if normalize_tool_name(name) in WRITE_TOOLS:
                serial.append(item)
            else:
                parallel.append(item)
        if parallel:
            with ThreadPoolExecutor(max_workers=min(8, len(parallel))) as pool:
                futs = {
                    pool.submit(self.execute, ctx, name, args): cid
                    for cid, name, args in parallel
                }
                for fut in as_completed(futs):
                    results[futs[fut]] = fut.result()
        for cid, name, args in serial:
            results[cid] = self.execute(ctx, name, args)
        return [(cid, results[cid]) for cid, _n, _a in calls]


def _create_pending_write(ctx: ToolContext, tool: str, args: dict[str, Any]) -> ToolResult:
    pending_id = new_id()
    clean_args = {k: v for k, v in args.items() if not str(k).startswith("_")}
    tool_call_id = str(args.get("_tool_call_id") or args.get("tool_call_id") or "")
    if ctx.session is not None:
        ctx.session.add(
            RagbasePendingAction(
                id=pending_id,
                action_type=tool,
                payload=clean_args,
                status="pending",
                proposed_by=ctx.proposed_by,
            )
        )
        ctx.session.add(
            RagbaseAuditLog(
                actor=ctx.proposed_by,
                action="agent_propose",
                detail={"action_type": tool, "payload": clean_args, "id": pending_id},
            )
        )
        ctx.session.flush()
    payload = {
        "pending_id": pending_id,
        "tool_name": tool,
        "tool_call_id": tool_call_id,
        "args": clean_args,
        "description": f"确认执行写工具 {tool}",
        "args_json": json.dumps(clean_args, ensure_ascii=False),
    }
    if ctx.pending_store is not None:
        ctx.pending_store[pending_id] = payload
    if ctx.emit_approval:
        ctx.emit_approval(payload)
    return ToolResult(
        success=True,
        output=f"已创建待确认操作 {pending_id}，等待用户批准",
        data={
            "pending_id": pending_id,
            "status": "pending",
            "requires_approval": True,
            "kind": "tool_approval",
            "tool_call_id": tool_call_id,
        },
    )


def _kb_id(ctx: ToolContext, args: dict[str, Any]) -> str:
    # 禁止默默绑空间里第一个库；必须请求或上下文显式给出
    kb = args.get("knowledge_base_id")
    if not kb:
        ids = args.get("knowledge_base_ids") or ctx.knowledge_base_ids
        kb = (ids or [None])[0]
    if not kb:
        raise ValueError("knowledge_base_id required")
    return str(kb)


def _search_knowledge(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    if ctx.retrieve is None:
        from ragbase.services.retriever import HybridSearchService

        if ctx.session is None:
            raise ValueError("no session")
        retrieve = HybridSearchService(ctx.session)
    else:
        retrieve = ctx.retrieve
    kb_ids = [str(x) for x in (args.get("knowledge_base_ids") or ctx.knowledge_base_ids or []) if x]
    if not kb_ids:
        kb_ids = [_kb_id(ctx, args)]
    limit = int(args.get("match_count") or args.get("top_k") or args.get("limit") or 5)
    knowledge_ids = list(args.get("knowledge_ids") or ctx.knowledge_ids or [])
    query_text = str(args.get("query_text") or args.get("query") or "")
    from ragbase.services.util import expand_search_queries

    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    queries = expand_search_queries(query_text) or [query_text]

    def _absorb(rows: list[Any], kb_id: str) -> None:
        for r in rows:
            d = r.to_dict() if hasattr(r, "to_dict") else dict(r)
            cid = str(d.get("id") or d.get("chunk_id") or "")
            if cid and cid in seen:
                continue
            if cid:
                seen.add(cid)
            d["knowledge_base_id"] = kb_id
            hits.append(d)

    for kb_id in kb_ids[:10]:
        for q in queries:
            # 先关键词：专名/部门名命中更准，再 hybrid 补语义召回
            _absorb(
                retrieve.HybridSearch(
                    kb_id,
                    SearchParams(
                        query_text=q,
                        match_count=limit,
                        knowledge_ids=knowledge_ids,
                        disable_vector_match=True,
                    ),
                ),
                kb_id,
            )
            _absorb(
                retrieve.HybridSearch(
                    kb_id,
                    SearchParams(
                        query_text=q,
                        match_count=limit,
                        knowledge_ids=knowledge_ids,
                    ),
                ),
                kb_id,
            )
    hits = hits[:limit]
    lines = []
    for i, h in enumerate(hits, 1):
        title = h.get("knowledge_title") or h.get("knowledge_filename") or "文档"
        lines.append(f"{i}. 〔{title}〕 {str(h.get('content') or '')[:300]}")
    return ToolResult(
        success=True,
        output="\n".join(lines) if lines else "未检索到相关内容",
        data={
            "hits": hits,
            "results": hits,
            "knowledge_base_ids": kb_ids,
            "knowledge_base_id": kb_ids[0] if kb_ids else "",
        },
    )


def _list_documents(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    if ctx.knowledge is None:
        from ragbase.services.knowledge import KnowledgeService

        knowledge = KnowledgeService(ctx.session)
    else:
        knowledge = ctx.knowledge
    kb_id = _kb_id(ctx, args)
    docs = [k.to_dict() for k in knowledge.ListKnowledge(kb_id)]
    return ToolResult(
        success=True,
        output=json.dumps(
            [{"id": d.get("id"), "title": d.get("title") or d.get("file_name")} for d in docs[:100]],
            ensure_ascii=False,
        ),
        data={"documents": docs},
    )


def _read_document(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    if ctx.knowledge is None or ctx.chunks is None:
        from ragbase.services.chunk import ChunkService
        from ragbase.services.knowledge import KnowledgeService

        knowledge = ctx.knowledge or KnowledgeService(ctx.session)
        chunks_svc = ctx.chunks or ChunkService(ctx.session)
    else:
        knowledge = ctx.knowledge
        chunks_svc = ctx.chunks
    kid = args.get("knowledge_id") or args.get("document_id") or args.get("id")
    if not kid:
        raise ValueError("knowledge_id required")
    kn = knowledge.GetKnowledge(str(kid))
    chunks = chunks_svc.ListKnowledgeChunks(str(kid))
    limit = int(args.get("limit") or 50)
    payload = {
        "knowledge": kn.to_dict(),
        "chunks": [c.to_dict() for c in chunks[:limit]],
    }
    text_parts = [str(c.content or "")[:400] for c in chunks[: min(10, limit)]]
    return ToolResult(
        success=True,
        output="\n---\n".join(text_parts) or "(空文档)",
        data=payload,
    )


def _search_conversations(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    query = str(args.get("query") or args.get("query_text") or "").strip().lower()
    store = ctx.messages_by_session or {}
    hits: list[dict[str, Any]] = []
    for sid, msgs in store.items():
        for m in msgs:
            content = str(m.get("content") or "")
            if not query or query in content.lower():
                hits.append(
                    {
                        "session_id": sid,
                        "message_id": m.get("id"),
                        "role": m.get("role"),
                        "content": content[:500],
                    }
                )
                if len(hits) >= int(args.get("limit") or 20):
                    break
        if len(hits) >= int(args.get("limit") or 20):
            break
    return ToolResult(
        success=True,
        output=json.dumps(hits, ensure_ascii=False) if hits else "[]",
        data={"messages": hits, "results": hits},
    )


def _ask_user(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    prompt_id = new_id()
    question = str(args.get("question") or args.get("prompt") or args.get("message") or "")
    payload = {
        "pending_id": prompt_id,
        "kind": "ask_user",
        "request": {"question": question, "options": args.get("options") or []},
        "question": question,
        "tool_call_id": args.get("tool_call_id") or "",
    }
    if ctx.pending_store is not None:
        ctx.pending_store[prompt_id] = {**payload, "status": "pending"}
    if ctx.emit_prompt:
        ctx.emit_prompt(payload)
    return ToolResult(
        success=True,
        output=f"已向用户提问，等待回答（prompt_id={prompt_id}）",
        data={
            "pending_id": prompt_id,
            "status": "waiting_human",
            "kind": "ask_user",
            "tool_call_id": payload.get("tool_call_id") or "",
        },
    )


def _thinking(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    thought = str(args.get("thought") or args.get("content") or "")
    return ToolResult(success=True, output=thought, data=args)


def _todo_write(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    return ToolResult(
        success=True,
        output=json.dumps(args.get("todos") or args, ensure_ascii=False),
        data=args,
    )


def _propose_reparse(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    kid = args.get("knowledge_id")
    if not kid:
        raise ValueError("knowledge_id required")
    kn = ctx.knowledge.ReparseKnowledge(str(kid))
    return ToolResult(
        success=True,
        output=f"已重新解析 {kn.id}",
        data={"knowledge_id": kn.id, "parse_status": kn.parse_status},
    )


def _propose_chunk_edit(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    cid = args.get("chunk_id")
    content = args.get("content")
    if not cid or content is None:
        raise ValueError("chunk_id and content required")
    ch = ctx.chunks.UpdateChunk(str(cid), str(content), editor_id=ctx.proposed_by)
    return ToolResult(
        success=True,
        output=f"已更新分块 {ch.id}",
        data={"chunk_id": ch.id, "content_revision": ch.content_revision},
    )


def build_registry(allowed: list[str] | None) -> ToolRegistry:
    from ragbase.agent.tools.collab_tools import COLLAB_HANDLERS
    from ragbase.agent.tools.data_tools import data_analysis, data_schema
    from ragbase.agent.tools.graph_tools import query_knowledge_graph
    from ragbase.agent.tools.automation_tools import AUTOMATION_HANDLERS
    from ragbase.agent.tools.memory_tools import search_memory
    from ragbase.agent.tools.web import web_fetch, web_search
    from ragbase.agent.tools.wiki_tools import WIKI_HANDLERS

    reg = ToolRegistry()
    implemented = {
        "search_knowledge": _search_knowledge,
        "list_documents": _list_documents,
        "read_document": _read_document,
        "search_conversations": _search_conversations,
        "search_memory": search_memory,
        "ask_user": _ask_user,
        "thinking": _thinking,
        "todo_write": _todo_write,
        "propose_reparse": _propose_reparse,
        "propose_chunk_edit": _propose_chunk_edit,
        "web_search": web_search,
        "web_fetch": web_fetch,
        "data_schema": data_schema,
        "data_analysis": data_analysis,
        "query_knowledge_graph": query_knowledge_graph,
        **WIKI_HANDLERS,
        **COLLAB_HANDLERS,
        **AUTOMATION_HANDLERS,
    }
    eff = effective_allowed_tools(allowed)
    for name in eff:
        if name in implemented:
            reg.register(name, implemented[name], allowed=True)
        else:

            def _stub(ctx: ToolContext, args: dict[str, Any], _n=name) -> ToolResult:
                raise scope_a_tool_error(_n)

            reg.register(name, _stub, allowed=True)

    # 未列入 allowed 的已实现工具：注册但不授权，便于调试
    for name, handler in implemented.items():
        if not reg.has(name):
            reg.register(name, handler, allowed=False)

    for name in stub_tool_names():
        if not reg.has(name):

            def _always_stub(ctx: ToolContext, args: dict[str, Any], _n=name) -> ToolResult:
                raise scope_a_tool_error(_n)

            reg.register(name, _always_stub, allowed=False)

    # 自动化操作对助手默认可用（与 Go x-agent automation.* 对齐）
    for name in AUTOMATION_HANDLERS:
        if reg.has(name):
            reg.register(name, AUTOMATION_HANDLERS[name], allowed=True)
    return reg


def build_default_registry(
    *,
    session: Any = None,
    knowledge_base_ids: list[str] | None = None,
    allowed_tools: list[str] | None = None,
    access_level: str = ACCESS_AUTO_WRITE,
    prompt_store: Any = None,
    message_store: Any = None,
) -> ToolRegistry:
    _ = (session, knowledge_base_ids, access_level, prompt_store, message_store)
    return build_registry(allowed_tools)
