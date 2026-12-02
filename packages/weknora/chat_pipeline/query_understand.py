"""对照 chat_pipeline/query_understand.go（改写 + 意图 + 图像描述 / VLM）。"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

from weknora.chat_pipeline.errors import PluginError
from weknora.chat_pipeline.types import (
    ChatManage,
    EventType,
    normalize_query_intent,
)
from weknora.models.runtime.vlm import build_vision_user_content
from weknora.types.placeholders import render_prompt_placeholders

_JSON_BLOCK = re.compile(r"\{[\s\S]*\}")
_SALVAGE_FIELD = re.compile(r'"([a-z_]+)"\s*:\s*"((?:[^"\\]|\\.)*)("?)')

_FALLBACK_SYSTEM = (
    "You are an intelligent assistant that rewrites the user question, classifies intent, "
    "and describes attached images. Output ONLY one JSON object: "
    '{"rewrite_query":"...","intent":"...","image_description":"..."}'
)
_FALLBACK_USER = (
    "Conversation history:\n{{conversation}}\n\n"
    "Current question:\n{{query}}\n\n"
    "Respond with JSON only."
)


def merge_image_desc_and_ocr(desc: str, ocr: str) -> tuple[str, bool]:
    """对照 mergeImageDescAndOCR。"""
    desc = (desc or "").strip()
    ocr = (ocr or "").strip()
    if not desc and not ocr:
        return "", False
    if not desc:
        return ocr, True
    if not ocr:
        return desc, True
    if ocr in desc:
        return desc, True
    return f"{desc}\n\n[OCR]\n{ocr}", True


def parse_structured_query_output(
    raw: str, fallback_query: str
) -> tuple[str, str, str, bool]:
    """返回 (rewrite_query, intent, image_description, ok)。解析失败时 ok=False。"""
    text = (raw or "").strip()
    if not text:
        return fallback_query, "", "", False

    def from_obj(data: dict[str, Any]) -> tuple[str, str, str, bool]:
        rq = ""
        for k in ("rewrite_query", "rewritten_query", "query", "question"):
            v = str(data.get(k) or "").strip()
            if v:
                rq = v
                break
        intent = normalize_query_intent(str(data.get("intent") or ""))
        desc = ""
        for k in (
            "image_description",
            "image_desc",
            "image_text",
            "image_ocr_text",
            "description",
        ):
            v = str(data.get(k) or "").strip()
            if v:
                desc = v
                break
        ocr = ""
        for k in ("ocr_text", "ocr", "full_ocr", "image_ocr", "ocr_content"):
            v = str(data.get(k) or "").strip()
            if v:
                ocr = v
                break
        image_desc, _ = merge_image_desc_and_ocr(desc, ocr)
        return (rq or fallback_query), intent, image_desc, True

    m = _JSON_BLOCK.search(text)
    if m:
        try:
            data = json.loads(m.group(0))
            if isinstance(data, dict):
                return from_obj(data)
        except Exception:
            pass

    fields: dict[str, str] = {}
    for sm in _SALVAGE_FIELD.finditer(text):
        key, val, closed = sm.group(1), sm.group(2), sm.group(3)
        if not closed and not (
            key.startswith("image_") or key == "description" or key.startswith("ocr")
        ):
            continue
        fields[key] = val
    if fields:
        return from_obj(fields)

    # 官方：解析失败保留原问与意图
    return fallback_query, "", "", False


def _apply_intent_prompt_override(
    chat: ChatManage,
    global_prompts: dict[str, str] | None,
) -> bool:
    """对照 applyIntentPromptOverride：智能体意图 prompt 优先，再全局 IntentSystemPrompts。"""
    intent_key = str(chat.intent or "")
    agent_raw = str((chat.intent_prompts or {}).get(intent_key) or "").strip()
    if agent_raw:
        chat.system_prompt_override = agent_raw
    if not str(chat.system_prompt_override or "").strip():
        global_prompts = global_prompts or {}
        g = str(global_prompts.get(intent_key) or "").strip()
        if g:
            chat.system_prompt_override = g
    if not str(chat.system_prompt_override or "").strip():
        return False
    chat.system_prompt = chat.system_prompt_override
    if chat.summary_config:
        chat.summary_config.prompt = chat.system_prompt_override
    return True


def image_urls(chat: ChatManage) -> list[str]:
    urls: list[str] = []
    for img in chat.images or []:
        if isinstance(img, str) and img.strip():
            urls.append(img.strip())
            continue
        if isinstance(img, dict):
            u = str(img.get("url") or img.get("data_uri") or img.get("src") or "").strip()
            if u:
                urls.append(u)
    return urls


def select_understand_model(session: Any, chat: ChatManage, has_images: bool):
    """
    对照 selectModel。
    有图：聊天视觉模型 → VLM 模型 → 降级文本。
    无图：query_understand_model_id → chat_model_id。
    返回 (client, use_images)。
    """
    from weknora.models.runtime import get_chat, get_vlm
    from weknora.services.model import ModelService

    svc = ModelService(session) if session is not None else None

    def _get_chat(model_id: str):
        if not model_id or svc is None:
            return None
        if model_id == "local-summary":
            from weknora.models.runtime.config import RuntimeConfig

            return get_chat(
                RuntimeConfig(
                    model_id="local-summary",
                    model_name="local-summary",
                    model_type="KnowledgeQA",
                    source="local",
                )
            )
        try:
            return get_chat(svc.GetModelByID(model_id))
        except Exception:
            return None

    def _get_vlm(model_id: str):
        if not model_id or svc is None:
            return None
        try:
            return get_vlm(svc.GetModelByID(model_id))
        except Exception:
            try:
                return _get_chat(model_id)
            except Exception:
                return None

    if has_images:
        if chat.chat_model_supports_vision:
            mid = (chat.chat_model_id or "").strip()
            m = _get_chat(mid)
            if m is not None:
                return m, True
        vlm_id = (chat.vlm_model_id or "").strip()
        if vlm_id:
            m = _get_vlm(vlm_id)
            if m is not None:
                return m, True
        # 官方：没有视觉模型仍可能继续文本改写
        mid = (chat.chat_model_id or "").strip()
        m = _get_chat(mid)
        return m, False

    text_id = (chat.query_understand_model_id or "").strip() or (chat.chat_model_id or "").strip()
    m = _get_chat(text_id)
    if m is None and (chat.query_understand_model_id or "").strip():
        m = _get_chat((chat.chat_model_id or "").strip())
    return m, False


def format_conversation_history(history: list[dict[str, Any]] | None) -> str:
    """对照 formatConversationHistory。"""
    items = list(history or [])
    if not items:
        return ""
    parts: list[str] = []
    for h in items:
        parts.append("------BEGIN------")
        parts.append("User question: " + str((h or {}).get("query") or ""))
        parts.append("Assistant answer: " + str((h or {}).get("answer") or ""))
        parts.append("------END------")
    return "\n".join(parts) + ("\n" if parts else "")


def memory_background(session: Any, chat: ChatManage) -> str:
    """对照 memoryBackground：把问者背景塞进改写 prompt，不写入 used_memories。"""
    if session is None:
        return ""
    try:
        from weknora.services.memory import MemoryService

        svc = MemoryService(session)
        if not hasattr(svc, "RetrievalContextFor"):
            return ""
        mem_ctx = svc.RetrievalContextFor()
    except Exception:
        return ""
    if mem_ctx is None:
        return ""
    if isinstance(mem_ctx, dict):
        background = str(mem_ctx.get("background") or "")
        interests = list(mem_ctx.get("interests") or [])
        documents = list(mem_ctx.get("documents") or [])
    else:
        background = str(getattr(mem_ctx, "background", "") or "")
        interests = list(getattr(mem_ctx, "interests", None) or [])
        documents = list(getattr(mem_ctx, "documents", None) or [])
    if not background and not interests and not documents:
        return ""

    parts = [
        '\n\n<asker_background note="背景仅用于消解指代和补全检索词，不要当作问题的一部分">'
    ]
    if background:
        parts.append("\n" + background)
    if interests:
        parts.append("\n长期关注：" + "、".join(str(x) for x in interests))
    if documents:
        parts.append("\n常查资料：" + "、".join(str(x) for x in documents))
    parts.append("\n</asker_background>")
    return "".join(parts)


def build_understand_prompts(
    chat: ChatManage, *, session: Any = None
) -> tuple[str, str]:
    """对照 buildPrompts：系统/用户改写模板 + 占位符。"""
    system_prompt = (getattr(chat, "rewrite_prompt_system", None) or "").strip()
    user_prompt = (getattr(chat, "rewrite_prompt_user", None) or "").strip()
    if not system_prompt or not user_prompt:
        try:
            from weknora.config.conversation import load_conversation_config

            conv = load_conversation_config()
            system_prompt = system_prompt or (conv.rewrite_prompt_system or "").strip()
            user_prompt = user_prompt or (conv.rewrite_prompt_user or "").strip()
        except Exception:
            pass
    if not system_prompt:
        system_prompt = _FALLBACK_SYSTEM
    if not user_prompt:
        user_prompt = _FALLBACK_USER

    query_content = chat.query or ""
    urls = image_urls(chat)
    if urls:
        query_content += f'\n\n<images_uploaded count="{len(urls)}" />'
    else:
        query_content += "\n\n<no_image_attached />"
    from weknora.types.message_attachment import build_attachments_prompt, coerce_attachments

    atts = coerce_attachments(chat.attachments)
    if atts:
        query_content += build_attachments_prompt(atts)
    else:
        query_content += "\n<no_document_attached />"
    query_content += memory_background(session, chat)

    vals = {
        "conversation": format_conversation_history(chat.history),
        "query": query_content,
        "language": chat.language or "",
    }
    return (
        render_prompt_placeholders(system_prompt, vals),
        render_prompt_placeholders(user_prompt, vals),
    )


def _response_content(resp: Any) -> str:
    if isinstance(resp, dict):
        return str(
            ((resp.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        )
    return str(getattr(resp, "content", "") or "")


class PluginQueryUnderstand:
    def activation_events(self) -> list[str]:
        return [EventType.QUERY_UNDERSTAND]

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
        chat.rewrite_query = chat.query or ""

        has_images = bool(image_urls(chat))
        need_rewrite = bool(chat.enable_rewrite)
        if not need_rewrite and not has_images:
            return next_fn()

        if session is None:
            return next_fn()

        try:
            model, use_images = select_understand_model(session, chat, has_images)
        except Exception:
            return next_fn()
        if model is None:
            return next_fn()

        system_content, user_content = build_understand_prompts(chat, session=session)
        urls = image_urls(chat) if use_images else []
        user_msg: dict[str, Any] = {
            "role": "user",
            "content": build_vision_user_content(user_content, urls),
        }
        messages = [
            {"role": "system", "content": system_content},
            user_msg,
        ]
        max_tokens = 2048 if use_images else 150

        try:
            if use_images and hasattr(model, "predict") and not hasattr(model, "chat"):
                resp = model.predict(user_content, image_urls=urls)
            else:
                resp = model.chat(
                    messages,
                    temperature=0.3,
                    max_tokens=max_tokens,
                )
            content = _response_content(resp)
            rq, intent, image_desc, ok = parse_structured_query_output(
                content, chat.query or ""
            )
            if ok:
                if rq:
                    chat.rewrite_query = rq
                chat.intent = intent
                if image_desc:
                    chat.image_description = image_desc
        except Exception:
            chat.rewrite_query = chat.query or ""

        if chat.image_description and chat.user_message_id and chat.session_id and session:
            _update_user_message_image_caption(session, chat)
        if not chat.needs_retrieval():
            try:
                from weknora.config.conversation import load_conversation_config

                conv = load_conversation_config()
                global_prompts = dict(conv.intent_system_prompts or {})
            except Exception:
                global_prompts = {}
            _apply_intent_prompt_override(chat, global_prompts)
        return next_fn()


def _update_user_message_image_caption(session: Any, chat: ChatManage) -> None:
    """对照 updateUserMessageImageCaption。"""
    try:
        from weknora.services.session import SessionService

        svc = SessionService(session)
        msg = svc.GetMessage(chat.session_id, chat.user_message_id)
        if not msg:
            return
        meta = dict(msg.get("meta") or {})
        images = list(meta.get("images") or [])
        if not images:
            images = list(chat.images or [])
        if not images:
            return
        first = dict(images[0]) if isinstance(images[0], dict) else {}
        first["caption"] = chat.image_description
        images[0] = first
        svc.UpdateMessageImages(chat.session_id, chat.user_message_id, images)
    except Exception:
        return
