"""快速问答：检索 → 组上下文 → 对话模型流式回答（无假工具时间线）。"""

from __future__ import annotations

from typing import Any, Iterator

from weknora.agent.events import complete_event, event, iter_answer_chunks, sse_line
from weknora.agent.types import CustomAgentConfig
from weknora.models.runtime import get_chat
from weknora.models.runtime.config import RuntimeConfig
from weknora.services.util import new_id
from weknora.types.models import SearchParams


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
    try:
        from weknora.services.model import ModelService

        row = ModelService(session).GetModelByID(mid)
        return get_chat(row)
    except Exception:
        # 模型缺失：快速问答允许摘录降级
        return None


def _extractive_answer(query: str, hits: list[dict[str, Any]]) -> str:
    if not hits:
        return f"未检索到与「{query}」相关的内容。"
    lines = [f"根据知识库检索，与「{query}」相关的依据：", ""]
    for i, h in enumerate(hits, 1):
        title = h.get("knowledge_title") or h.get("knowledge_filename") or "文档"
        lines.append(f"{i}. 〔{title}〕 {str(h.get('content') or '')[:220]}")
    lines.append("")
    lines.append("（无可用对话模型时降级为摘录；引用请核对原文。）")
    return "\n".join(lines)


def _build_prompt(query: str, hits: list[dict[str, Any]], system_prompt: str) -> list[dict[str, str]]:
    ctx_parts = []
    for i, h in enumerate(hits, 1):
        title = h.get("knowledge_title") or h.get("knowledge_filename") or "文档"
        ctx_parts.append(f"[{i}] {title}\n{h.get('content') or ''}")
    context = "\n\n".join(ctx_parts) if ctx_parts else "(无检索结果)"
    sys = system_prompt or "你是知识库问答助手。根据给定资料回答用户问题，不要编造。"
    user = f"资料：\n{context}\n\n问题：{query}"
    return [
        {"role": "system", "content": sys},
        {"role": "user", "content": user},
    ]


def run_quick_answer(
    *,
    session: Any,
    retrieve: Any,
    config: CustomAgentConfig,
    query: str,
    knowledge_base_ids: list[str],
    knowledge_ids: list[str] | None = None,
    req_id: str | None = None,
    assistant_message_id: str | None = None,
) -> Iterator[str]:
    """产出 SSE 字符串。事件：answer + complete（无 tool 时间线）。"""
    req_id = req_id or new_id()
    assistant_message_id = assistant_message_id or new_id()
    event_id = f"ans-{new_id()[:8]}"

    kb_id = (knowledge_base_ids or [None])[0]
    hits: list[dict[str, Any]] = []
    if kb_id:
        params = SearchParams(
            query_text=query,
            match_count=int(config.embedding_top_k or 10),
            knowledge_ids=list(knowledge_ids or []),
        )
        hits = [r.to_dict() for r in retrieve.HybridSearch(str(kb_id), params)]

    yield sse_line(
        event(
            "agent_query",
            req_id=req_id,
            assistant_message_id=assistant_message_id,
        )
    )

    chat = _resolve_chat(session, config.resolved_model_id())
    if chat is None:
        answer = _extractive_answer(query, hits)
    else:
        messages = _build_prompt(query, hits, config.system_prompt)
        try:
            resp = chat.chat(
                messages,
                temperature=config.temperature,
                max_tokens=config.max_completion_tokens or None,
            )
            answer = (
                ((resp.get("choices") or [{}])[0].get("message") or {}).get("content")
                or ""
            ).strip()
            if not answer:
                answer = _extractive_answer(query, hits)
        except Exception:
            answer = _extractive_answer(query, hits)

    for ev in iter_answer_chunks(
        req_id,
        answer,
        event_id=event_id,
        refs=hits,
        assistant_message_id=assistant_message_id,
    ):
        yield sse_line(ev)

    yield sse_line(
        complete_event(
            req_id,
            assistant_message_id=assistant_message_id,
            answer=answer,
            refs=hits,
        )
    )
