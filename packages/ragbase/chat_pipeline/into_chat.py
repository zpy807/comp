"""对照 chat_pipeline/into_chat_message.go + common.prepareMessagesWithHistory。"""

from __future__ import annotations

import html
from typing import Any, Callable

from ragbase.chat_pipeline.errors import ErrTemplateExecute, PluginError
from ragbase.chat_pipeline.types import ChatManage, EventType
from ragbase.config.prompt_templates import (
    SOURCE_DATA_BOUNDARY_PROMPT,
    SOURCED_ANSWER_OUTPUT_PROMPT,
    resolve_context_template,
)
from ragbase.searchutil.image_evidence import MAX_CONTEXT_IMAGES, context_images
from ragbase.types.placeholders import render_prompt_placeholders
from ragbase.utils.security import ValidateInput


def pre_boost_score(hit: dict[str, Any] | None) -> float:
    """对照 reranking.PreBoostScore。"""
    if not hit:
        return 0.0
    meta = hit.get("metadata") or {}
    if isinstance(meta, dict):
        raw = meta.get("composite_score") or meta.get("CompositeScore")
        if raw is not None:
            try:
                return float(raw)
            except (TypeError, ValueError):
                pass
    try:
        return float(hit.get("score") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def append_data_analysis_failure_note(user_content: str, failure: dict | None) -> str:
    """对照 appendDataAnalysisFailureNote。"""
    if not failure:
        return user_content
    target = str(failure.get("file_name") or "").strip() or "the tabular document"
    reason = str(failure.get("reason") or "").strip() or "SQL data analysis failed"
    note = (
        f'\n\n[Data Analysis Notice: Automated SQL data analysis on "{target}" '
        f"failed ({reason}). Do not manually calculate or fabricate exact totals, "
        "aggregations, or percentage shares from partial text excerpts; if answering "
        "the user's question requires exact statistics over this table, explicitly "
        "state that structured data analysis failed.]"
    )
    return user_content + note


def _append_multimodal_and_attachments(chat: ChatManage, user_content: str) -> str:
    """对照 IntoChatMessage：图片描述 / 引用 / 附件注入。"""
    from ragbase.types.message_attachment import build_attachments_prompt, coerce_attachments

    out = user_content or ""
    if chat.image_description and not chat.chat_model_supports_vision:
        out += f"\n\n[用户上传图片内容]\n{chat.image_description}"
    if chat.quoted_context:
        out += f"\n\n{chat.quoted_context}"
    atts = coerce_attachments(chat.attachments)
    if atts:
        out += build_attachments_prompt(atts)
    return out


def build_document_header(results: list[dict[str, Any]]) -> str:
    """对照 buildDocumentHeader。"""
    seen: set[str] = set()
    docs: list[tuple[str, str, str]] = []
    for r in results:
        kid = str(r.get("knowledge_id") or "")
        if not kid or kid in seen:
            continue
        seen.add(kid)
        title = str(r.get("knowledge_title") or r.get("knowledge_filename") or "").strip()
        if not title:
            continue
        desc = str(r.get("knowledge_description") or "")
        meta = str(r.get("knowledge_custom_metadata") or "")
        docs.append((title, desc, meta))
    if not docs:
        return ""
    parts = ["<documents>"]
    for title, desc, meta in docs:
        parts.append("<document>")
        parts.append(f"<title>{html.escape(title)}</title>")
        if desc:
            parts.append(f"<description>{html.escape(desc)}</description>")
        if meta:
            parts.append(f"<metadata>{html.escape(meta)}</metadata>")
        parts.append("</document>")
    parts.append("</documents>")
    return "\n".join(parts)


def get_enriched_passage_for_chat(result: dict[str, Any]) -> str:
    """对照 getEnrichedPassageForChat。"""
    from ragbase.searchutil.imageinfo import (
        clear_image_info_text_matching_body,
        enrich_content_with_image_info_for_chat,
        is_image_child_chunk_type,
    )

    content = str(result.get("content") or "")
    image_info = str(result.get("image_info") or "")
    if not content and not image_info:
        return ""
    if not image_info:
        return content
    ctype = str(result.get("chunk_type") or "")
    if is_image_child_chunk_type(ctype):
        # 独立图像命中：正文可能只有 OCR；保留已有 Markdown 图链
        image_info = clear_image_info_text_matching_body(image_info, content, ctype)
    return enrich_content_with_image_info_for_chat(content, image_info)


def _context_template(chat: ChatManage) -> str:
    return resolve_context_template(
        content=chat.summary_config.context_template or "",
        template_id=getattr(chat, "context_template_id", "") or "",
    )


def build_rendered_contexts(
    chat: ChatManage,
) -> tuple[str, list[dict[str, Any]]]:
    """把 MergeResult 编成官方 <context> / FAQ 分源结构；顺带返回 context 顺序。"""
    merge = list(chat.merge_result or chat.effective_refs())
    faq_results: list[dict[str, Any]] = []
    doc_results: list[dict[str, Any]] = []
    exact_faq = -1
    has_high = False
    context_order: list[dict[str, Any]] = []

    if chat.faq_priority_enabled:
        for result in merge:
            if str(result.get("chunk_type") or "") == "faq":
                faq_results.append(result)
                if (
                    not has_high
                    and pre_boost_score(result) >= float(chat.faq_direct_answer_threshold or 0.9)
                ):
                    has_high = True
                    exact_faq = len(faq_results) - 1
            else:
                doc_results.append(result)

    all_results = merge
    if chat.faq_priority_enabled and faq_results:
        all_results = faq_results + doc_results

    parts: list[str] = []
    header = build_document_header(all_results)
    if header:
        parts.append(header)

    if chat.faq_priority_enabled and faq_results:
        parts.append('<source type="faq" priority="high">')
        for i, result in enumerate(faq_results):
            passage = get_enriched_passage_for_chat(result)
            context_order.append(result)
            if i == exact_faq:
                parts.append(
                    f'<context id="FAQ-{i + 1}" match="exact">{passage}</context>'
                )
            else:
                parts.append(f'<context id="FAQ-{i + 1}">{passage}</context>')
        parts.append("</source>")
        if doc_results:
            parts.append('<source type="document" priority="supplementary">')
            for i, result in enumerate(doc_results):
                passage = get_enriched_passage_for_chat(result)
                context_order.append(result)
                parts.append(f'<context id="DOC-{i + 1}">{passage}</context>')
            parts.append("</source>")
    else:
        ctx_lines = []
        for i, result in enumerate(merge):
            passage = get_enriched_passage_for_chat(result)
            context_order.append(result)
            ctx_lines.append(f'<context id="{i + 1}">{passage}</context>')
        if ctx_lines:
            parts.append("\n".join(ctx_lines))

    return "\n".join(parts), context_order


def prepare_system_prompt(chat: ChatManage) -> str:
    """对照 prepareMessagesWithHistory 的 system 段。"""
    base = chat.system_prompt_override or chat.system_prompt or chat.summary_config.prompt or ""
    if not base:
        base = (
            "你是知识库问答助手。只能根据给定资料回答；资料不足时明确说知识库里没有找到，"
            "不要用通用常识补全或编造。"
        )
    system = render_prompt_placeholders(
        base,
        {
            "query": chat.query or "",
            "language": chat.language or "",
            "contexts": chat.rendered_contexts or "",
        },
    )
    system = (
        f"{system}\n\n{SOURCE_DATA_BOUNDARY_PROMPT}\n\n{SOURCED_ANSWER_OUTPUT_PROMPT}"
    )
    mem = (chat.memory_prompt or "").strip()
    if mem:
        system = f"{system}{mem if mem.startswith(chr(10)) else chr(10) + mem}"
    return system


def prepare_chat_messages(chat: ChatManage) -> list[dict[str, Any]]:
    """对照 prepareMessagesWithHistory：用户图在前，检索图在后。"""
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": prepare_system_prompt(chat)}
    ]
    for h in chat.history or []:
        q = str(h.get("query") or "").strip()
        a = str(h.get("answer") or "").strip()
        if q:
            messages.append({"role": "user", "content": q})
        if a:
            messages.append({"role": "assistant", "content": a})
    user_msg: dict[str, Any] = {
        "role": "user",
        "content": chat.user_content or chat.query or "",
    }
    if chat.chat_model_supports_vision and (
        list(chat.images or []) or list(chat.context_images or [])
    ):
        user_msg["images"] = list(chat.images or []) + list(chat.context_images or [])
    messages.append(user_msg)
    return messages


def attach_context_images(
    chat: ChatManage,
    contexts: list[dict[str, Any]],
    *,
    read_chunk_image: Callable[[dict[str, Any]], bytes] | None = None,
) -> None:
    """对照 attachContextImages。"""
    chat.context_images = []
    chat.context_image_chunk_ids = []
    if not chat.chat_model_supports_vision or read_chunk_image is None:
        return
    images, positions = context_images(
        contexts, read_chunk_image, MAX_CONTEXT_IMAGES
    )
    if not images:
        return
    chat.context_images = list(images)
    named: list[str] = []
    for pos in positions:
        if 0 <= pos < len(contexts):
            named.append(str(contexts[pos].get("id") or ""))
        else:
            named.append("")
    chat.context_image_chunk_ids = named


def persist_rendered_content(session: Any, chat: ChatManage) -> None:
    """对照 persistRenderedContent：把 RAG 后的 UserContent 写回用户消息。"""
    mid = str(chat.user_message_id or "").strip()
    content = chat.user_content or ""
    if not mid or not content:
        return
    if content == (chat.query or ""):
        return
    if session is None:
        return
    try:
        from ragbase.services.session import SessionService

        SessionService(session).UpdateMessageRenderedContent(
            chat.session_id, mid, content
        )
    except Exception:
        return


class PluginIntoChatMessage:
    def activation_events(self) -> list[str]:
        return [EventType.INTO_CHAT_MESSAGE]

    def on_event(
        self,
        event_type: str,
        chat: ChatManage,
        next_fn: Callable[[], PluginError | None],
        *,
        session: Any = None,
        retrieve: Any = None,
    ) -> PluginError | None:
        _ = event_type, retrieve
        refs = chat.effective_refs()
        # 官方以 MergeResult 为主；无 merge 时用 effective_refs 回填，便于测试
        if not chat.merge_result and refs:
            chat.merge_result = list(refs)
        chat.final_refs = list(chat.merge_result or refs)

        tpl = _context_template(chat)
        safe_query, ok = ValidateInput(chat.query or "")
        if not ok:
            return ErrTemplateExecute

        read_image = None
        if session is not None and chat.chat_model_supports_vision:
            try:
                from ragbase.services.knowledge_base import KnowledgeBaseService

                kb_svc = KnowledgeBaseService(session)
                read_image = kb_svc.ReadChunkImage
            except Exception:
                read_image = None

        # 意图判定无需检索：仍走模板，contexts 为空
        if not chat.needs_retrieval():
            user_content = safe_query
            rewrite = (chat.rewrite_query or "").strip()
            if rewrite:
                safe_rewrite, rewrite_ok = ValidateInput(rewrite)
                if rewrite_ok:
                    user_content = safe_rewrite
            user_content = _append_multimodal_and_attachments(chat, user_content)
            chat.rendered_contexts = ""
            if tpl:
                chat.user_content = render_prompt_placeholders(
                    tpl,
                    {
                        "query": user_content,
                        "contexts": "",
                        "language": chat.language or "",
                    },
                )
            else:
                chat.user_content = user_content
            chat.user_content = append_data_analysis_failure_note(
                chat.user_content, chat.data_analysis_failure
            )
            chat.chat_messages = prepare_chat_messages(chat)
            return next_fn()

        rendered, context_order = build_rendered_contexts(chat)
        chat.rendered_contexts = rendered
        user_content = render_prompt_placeholders(
            tpl,
            {
                "query": safe_query,
                "contexts": chat.rendered_contexts,
                "language": chat.language or "",
            },
        )
        # 官方：先拼图描述，再挂检索图，再引用/附件
        if chat.image_description and not chat.chat_model_supports_vision:
            user_content += f"\n\n[用户上传图片内容]\n{chat.image_description}"
        attach_context_images(chat, context_order, read_chunk_image=read_image)
        if chat.quoted_context:
            user_content += f"\n\n{chat.quoted_context}"
        from ragbase.types.message_attachment import build_attachments_prompt, coerce_attachments

        atts = coerce_attachments(chat.attachments)
        if atts:
            user_content += build_attachments_prompt(atts)
        # 官方 IntoChat 不往 user 拼 no_match_prefix；无命中走 ErrSearchNothing → fallback

        chat.user_content = append_data_analysis_failure_note(
            user_content, chat.data_analysis_failure
        )
        chat.chat_messages = prepare_chat_messages(chat)
        persist_rendered_content(session, chat)
        return next_fn()
