"""对照 session_knowledge_qa.handleFallbackResponse（fixed / model）。"""

from __future__ import annotations

from typing import Any

from ragbase.chat_pipeline.types import ChatManage
from ragbase.config.prompt_templates import (
    SOURCE_DATA_BOUNDARY_PROMPT,
    SOURCED_ANSWER_OUTPUT_PROMPT,
)
from ragbase.types.placeholders import render_prompt_placeholders

_DEFAULT_FIXED = "Sorry, I am unable to answer this question."


def append_history_messages(
    messages: list[dict[str, str]], history: list[dict[str, Any]] | None
) -> list[dict[str, str]]:
    """对照 AppendHistoryMessages。"""
    for item in history or []:
        q = str((item or {}).get("query") or "").strip()
        a = str((item or {}).get("answer") or "").strip()
        if q:
            messages.append({"role": "user", "content": q})
        if a:
            messages.append({"role": "assistant", "content": a})
    return messages


def build_kb_document_listing(session: Any, chat: ChatManage) -> str:
    """对照 buildKBDocumentListing：最多 50 条启用文档标题。"""
    if session is None:
        return ""
    kb_ids: list[str] = []
    seen: set[str] = set()
    for t in chat.search_targets or []:
        kid = str(getattr(t, "knowledge_base_id", "") or "")
        if kid and kid not in seen:
            seen.add(kid)
            kb_ids.append(kid)
    for kid in chat.knowledge_base_ids or []:
        s = str(kid or "")
        if s and s not in seen:
            seen.add(s)
            kb_ids.append(s)
    if not kb_ids:
        return ""

    from ragbase.store.db import RagbaseKnowledge

    lines: list[str] = []
    max_documents = 50
    for kb_id in kb_ids:
        if len(lines) >= max_documents:
            break
        try:
            rows = (
                session.query(RagbaseKnowledge)
                .filter(
                    RagbaseKnowledge.knowledge_base_id == kb_id,
                    RagbaseKnowledge.deleted_at.is_(None),
                )
                .all()
            )
        except Exception:
            continue
        for k in rows:
            if len(lines) >= max_documents:
                break
            if str(getattr(k, "enable_status", "") or "enabled") not in ("", "enabled"):
                continue
            title = str(getattr(k, "title", "") or getattr(k, "file_name", "") or "").strip()
            if not title:
                continue
            line = f"- {title}"
            file_type = str(getattr(k, "file_type", "") or "").strip()
            if file_type:
                line += f" ({file_type})"
            desc = str(getattr(k, "description", "") or "").strip()
            if desc:
                if len(desc) > 100:
                    desc = desc[:100] + "..."
                line += f": {desc}"
            lines.append(line)
    if not lines:
        return ""
    if len(lines) >= max_documents:
        lines.append(f"... (showing first {max_documents} documents)")
    return "\n".join(lines) + "\n"


def render_fallback_prompt(session: Any, chat: ChatManage) -> str:
    """对照 renderFallbackPrompt。"""
    query = (chat.rewrite_query or "").strip() or (chat.query or "")
    kb_documents = build_kb_document_listing(session, chat)
    result = render_prompt_placeholders(
        chat.fallback_prompt or "",
        {
            "query": query,
            "language": chat.language or "",
            "kb_documents": kb_documents,
        },
    )
    if (chat.image_description or "").strip() and not chat.chat_model_supports_vision:
        result += "\n\n[用户上传图片内容]\n" + chat.image_description
    if (chat.quoted_context or "").strip():
        result += "\n\n" + chat.quoted_context
    return result


def build_fallback_messages(chat: ChatManage, prompt_content: str) -> list[dict[str, Any]]:
    """对照 buildFallbackMessages：system(指令) + 历史 + 用户问题。"""
    messages: list[dict[str, Any]] = []
    if prompt_content.strip():
        messages.append(
            {
                "role": "system",
                "content": (
                    prompt_content
                    + "\n\n"
                    + SOURCE_DATA_BOUNDARY_PROMPT
                    + "\n\n"
                    + SOURCED_ANSWER_OUTPUT_PROMPT
                ),
            }
        )
    append_history_messages(messages, chat.history)
    query = (chat.rewrite_query or "").strip() or (chat.query or "")
    user_msg: dict[str, Any] = {"role": "user", "content": query}
    if chat.chat_model_supports_vision and chat.images:
        user_msg["images"] = list(chat.images)
    messages.append(user_msg)
    return messages


def prepare_fallback_messages(
    chat: ChatManage, prompt_content: str
) -> tuple[list[dict[str, Any]], Any]:
    """对照 prepareFallbackMessages：挂协议提示 + EncodeMessages。"""
    from ragbase.modelcontext import Registry, new_registry

    messages = build_fallback_messages(chat, prompt_content)
    registry: Registry = new_registry(chat.CitationsEnabled())
    prompt = registry.ProtocolPrompt()
    if messages and messages[0].get("role") == "system":
        base = str(messages[0].get("content") or "").rstrip(" \t\r\n")
        messages[0]["content"] = base + prompt
    else:
        messages = [{"role": "system", "content": prompt.strip()}] + messages
    return registry.EncodeMessages(messages), registry


def emit_fallback_answer(chat: ChatManage, content: str) -> None:
    """对照 emitFallbackAnswer：answer + is_fallback。"""
    bus = chat.event_bus
    if bus is None:
        return
    try:
        bus.emit(
            "answer",
            content=content or "",
            done=True,
            data={"is_fallback": True},
            is_fallback=True,
        )
    except Exception:
        pass


def handle_fallback_response(session: Any, chat: ChatManage) -> str:
    strategy = (chat.fallback_strategy or "").strip().lower()
    if strategy == "model":
        return handle_model_fallback(session, chat)
    return handle_fixed_fallback(chat)


def handle_fixed_fallback(chat: ChatManage) -> str:
    text = (chat.fallback_response or "").strip() or _DEFAULT_FIXED
    chat.chat_response = text
    chat.is_fallback = True
    emit_fallback_answer(chat, text)
    return text


def handle_model_fallback(session: Any, chat: ChatManage) -> str:
    prompt = (chat.fallback_prompt or "").strip()
    if not prompt:
        return handle_fixed_fallback(chat)
    # 官方：无 EventBus 时退回 fixed（流式兜底依赖总线）
    if chat.event_bus is None:
        return handle_fixed_fallback(chat)

    try:
        prompt_content = render_fallback_prompt(session, chat)
    except Exception:
        return handle_fixed_fallback(chat)
    if not prompt_content.strip():
        return handle_fixed_fallback(chat)

    messages, model_context = prepare_fallback_messages(chat, prompt_content)
    try:
        from ragbase.modelcontext import SummarizeLeaks
        from ragbase.models.runtime import get_chat
        from ragbase.models.runtime.config import RuntimeConfig
        from ragbase.services.model import ModelService

        leaks = model_context.LeakedIdentifiers(messages)
        if leaks:
            # 官方打 Warn；本仓先吞掉，避免打断兜底
            _ = SummarizeLeaks(leaks)

        mid = (chat.chat_model_id or "").strip() or "local-summary"
        if mid == "local-summary":
            chat_model = get_chat(
                RuntimeConfig(
                    model_id="local-summary",
                    model_name="local-summary",
                    model_type="KnowledgeQA",
                    source="local",
                )
            )
        else:
            if session is None:
                return handle_fixed_fallback(chat)
            row = ModelService(session).GetModelByID(mid)
            chat_model = get_chat(row)

        # 优先真流式；收尾统一 DecodeOutputText（对齐 consumeFallbackStream）
        answer = ""
        decoder = model_context.StreamDecoder()
        if hasattr(chat_model, "chat_stream"):
            try:
                for delta in chat_model.chat_stream(
                    messages,
                    temperature=chat.summary_config.temperature,
                    max_tokens=chat.summary_config.max_completion_tokens or None,
                ):
                    piece = str(delta or "")
                    if not piece:
                        continue
                    visible = decoder.Feed(piece)
                    if not visible:
                        continue
                    answer += visible
                    bus = chat.event_bus
                    if bus is not None:
                        bus.emit(
                            "answer",
                            content=visible,
                            done=False,
                            data={"is_fallback": True},
                            is_fallback=True,
                        )
                tail = decoder.Flush()
                if tail:
                    answer += tail
                    bus = chat.event_bus
                    if bus is not None:
                        bus.emit(
                            "answer",
                            content=tail,
                            done=False,
                            data={"is_fallback": True},
                            is_fallback=True,
                        )
            except Exception:
                answer = ""
        if not answer:
            resp = chat_model.chat(
                messages,
                temperature=chat.summary_config.temperature,
                max_tokens=chat.summary_config.max_completion_tokens or None,
            )
            raw = (
                ((resp.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            ).strip()
            answer = model_context.DecodeOutputText(raw)
        if not answer:
            return handle_fixed_fallback(chat)
        chat.chat_response = answer
        chat.is_fallback = True
        emit_fallback_answer(chat, answer)
        return answer
    except Exception:
        return handle_fixed_fallback(chat)
