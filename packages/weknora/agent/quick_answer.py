"""快速问答：走官方 KnowledgeQA 阶段链（chat_pipeline），不再用缩水单文件逻辑。"""

from __future__ import annotations

from typing import Any, Iterator

from weknora.agent.types import CustomAgentConfig
from weknora.chat_pipeline.runner import run_knowledge_qa_pipeline


def _resolve_chat(session: Any, model_id: str):
    # 兼容 engine.py 等旧引用
    from weknora.models.runtime import get_chat
    from weknora.models.runtime.config import RuntimeConfig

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
    sys = system_prompt or (
        "你是知识库问答助手。只能根据给定资料回答；资料不足时明确说知识库里没有找到，"
        "不要用通用常识补全或编造。"
    )
    if not hits:
        user = (
            f"资料：\n{context}\n\n问题：{query}\n\n"
            "当前没有检索到任何资料。请直接说明知识库中未找到相关内容，不要展开常识性列举。"
        )
    else:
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
    session_id: str = "",
) -> Iterator[str]:
    """产出 SSE：内部执行官方阶段链 CHUNK_SEARCH→RERANK→MERGE→FILTER→INTO→CHAT。"""
    yield from run_knowledge_qa_pipeline(
        session=session,
        retrieve=retrieve,
        config=config,
        query=query,
        knowledge_base_ids=knowledge_base_ids,
        knowledge_ids=knowledge_ids,
        req_id=req_id,
        assistant_message_id=assistant_message_id,
        session_id=session_id,
    )
