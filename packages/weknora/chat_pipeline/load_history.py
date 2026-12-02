"""对照 chat_pipeline/load_history.go + common.loadAndProcessHistory。"""

from __future__ import annotations

import re
from typing import Any, Callable

from weknora.chat_pipeline.errors import PluginError
from weknora.chat_pipeline.types import ChatManage, EventType

_THINK_TAGS = re.compile(r"<think>[\s\S]*?</think>", re.IGNORECASE)


def upload_only_question(locale: str = "") -> str:
    """对照 types.UploadOnlyQuestion。"""
    if str(locale or "").startswith("zh"):
        return "请根据我上传的内容回答。"
    return "Please answer based on what I uploaded."


def extract_image_captions(images: list[Any] | None) -> str:
    """对照 extractImageCaptions。"""
    parts: list[str] = []
    for img in images or []:
        if isinstance(img, dict):
            cap = str(img.get("caption") or img.get("Caption") or "").strip()
        else:
            cap = str(getattr(img, "caption", "") or "").strip()
        if cap:
            parts.append(cap)
    return "\n".join(parts)


def _message_images(message: dict[str, Any]) -> list[Any]:
    imgs = message.get("images")
    if imgs:
        return list(imgs)
    meta = message.get("meta") or {}
    if isinstance(meta, dict):
        return list(meta.get("images") or [])
    return []


def _message_attachments(message: dict[str, Any]) -> list[Any]:
    atts = message.get("attachments")
    if atts:
        return list(atts)
    meta = message.get("meta") or {}
    if isinstance(meta, dict):
        return list(meta.get("attachments") or [])
    return []


def load_and_process_history(
    messages: list[dict[str, Any]],
    max_rounds: int,
    *,
    language: str = "",
) -> list[dict[str, Any]]:
    """对照 loadAndProcessHistory：按 request_id 组成 query/answer 轮次。"""
    from weknora.types.message_attachment import build_attachments_prompt, coerce_attachments

    history_map: dict[str, dict[str, Any]] = {}
    for message in messages:
        rid = str(message.get("request_id") or message.get("id") or "")
        if not rid:
            continue
        h = history_map.setdefault(
            rid,
            {"query": "", "answer": "", "create_at": "", "knowledge_references": []},
        )
        role = str(message.get("role") or "")
        content = str(message.get("content") or "")
        created = str(message.get("created_at") or "")
        if role == "user":
            images = _message_images(message)
            attachments = _message_attachments(message)
            query = content
            # 官方：纯上传无正文时用 UploadOnlyQuestion 占位
            if not str(query or "").strip() and (images or attachments):
                query = upload_only_question(language)
            h["query"] = query
            h["create_at"] = created or h["create_at"]
            desc = extract_image_captions(images)
            if desc:
                h["query"] += f"\n\n[用户上传图片内容]\n{desc}"
            atts = coerce_attachments(attachments)
            if atts:
                h["query"] += build_attachments_prompt(atts)
        else:
            h["answer"] = _THINK_TAGS.sub("", content)
            refs = message.get("knowledge_references") or []
            if refs:
                h["knowledge_references"] = list(refs)
            if created and (not h["create_at"] or created > h["create_at"]):
                h["create_at"] = created
        history_map[rid] = h

    history_list = [
        h for h in history_map.values() if h.get("query") and h.get("answer")
    ]
    history_list.sort(key=lambda h: str(h.get("create_at") or ""), reverse=True)
    if max_rounds > 0 and len(history_list) > max_rounds:
        history_list = history_list[:max_rounds]
    history_list.reverse()
    return history_list


class PluginLoadHistory:
    def activation_events(self) -> list[str]:
        return [EventType.LOAD_HISTORY]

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
        # 官方：MaxRounds<=0 表示多轮关闭，不回落全局默认
        if int(chat.max_rounds or 0) <= 0:
            chat.history = []
            chat.history_loaded = True
            return next_fn()

        max_rounds = int(chat.max_rounds)
        fetch_count = max_rounds * 2 + 10
        messages: list[dict[str, Any]] = []
        if session is not None and chat.session_id:
            try:
                from weknora.services.session import SessionService

                messages = SessionService(session).ListMessages(
                    chat.session_id, limit=fetch_count
                )
            except Exception:
                messages = []

        chat.history = load_and_process_history(
            messages, max_rounds, language=chat.language or ""
        )
        chat.history_loaded = True
        return next_fn()
