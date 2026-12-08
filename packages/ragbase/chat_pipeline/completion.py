"""对照 chat_pipeline/chat_completion_stream.go：远程 token 流式 → EventBus/token_sink。"""

from __future__ import annotations

from typing import Any, Callable

from ragbase.chat_pipeline.errors import PluginError
from ragbase.chat_pipeline.types import ChatManage, EventType

# 对照 EmptyTruncatedAnswerFallback
EMPTY_TRUNCATED_ANSWER_FALLBACK = (
    "Sorry, this answer hit the model's per-response output limit "
    "before any text was produced. Try narrowing the question, or raise max_completion_tokens."
)


def is_length_finish_reason(reason: str) -> bool:
    return (reason or "").strip().lower() in (
        "length",
        "max_tokens",
        "max_output_tokens",
    )


def _build_messages(chat: ChatManage) -> list[dict[str, str]]:
    messages = list(chat.chat_messages)
    if messages:
        return messages
    out: list[dict[str, str]] = []
    for h in chat.history or []:
        q = str(h.get("query") or "").strip()
        a = str(h.get("answer") or "").strip()
        if q:
            out.append({"role": "user", "content": q})
        if a:
            out.append({"role": "assistant", "content": a})
    out.append({"role": "user", "content": chat.user_content or chat.query})
    return out


def _resolve_chat_model(session: Any, chat: ChatManage) -> Any:
    from ragbase.models.runtime import get_chat
    from ragbase.models.runtime.config import RuntimeConfig
    from ragbase.services.model import ModelService

    mid = (chat.chat_model_id or "").strip() or "local-summary"
    if mid == "local-summary":
        return get_chat(
            RuntimeConfig(
                model_id="local-summary",
                model_name="local-summary",
                model_type="KnowledgeQA",
                source="local",
            )
        )
    row = ModelService(session).GetModelByID(mid)
    return get_chat(row)


def _refs_fallback_answer(chat: ChatManage) -> str:
    lines = [f"根据知识库检索，与「{chat.query}」相关的依据：", ""]
    for i, h in enumerate(chat.final_refs, 1):
        title = h.get("knowledge_title") or h.get("knowledge_filename") or "文档"
        lines.append(f"{i}. 〔{title}〕 {str(h.get('content') or '')[:220]}")
    return "\n".join(lines)


class PluginChatCompletion:
    def activation_events(self) -> list[str]:
        return [EventType.CHAT_COMPLETION_STREAM]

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
        messages = _build_messages(chat)
        try:
            chat_model = _resolve_chat_model(session, chat)
            temperature = (
                chat.temperature if chat.temperature else chat.summary_config.temperature
            )
            max_tokens = (
                chat.max_completion_tokens
                or chat.summary_config.max_completion_tokens
                or None
            )

            # 有 token_sink / event_bus：走真流式；否则同步 chat()
            use_stream = chat.token_sink is not None or chat.event_bus is not None
            parts: list[str] = []
            finish_reason = ""

            if use_stream and hasattr(chat_model, "chat_stream"):
                for piece in chat_model.chat_stream(
                    messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                ):
                    delta = str(piece.get("content") or "")
                    if piece.get("finish_reason"):
                        finish_reason = str(piece.get("finish_reason") or "")
                    if delta:
                        parts.append(delta)
                        if chat.token_sink is not None:
                            chat.token_sink(delta, done=False)
                        if chat.event_bus is not None:
                            chat.event_bus.emit("answer", content=delta, done=False)
                    if piece.get("done"):
                        break

                answer = "".join(parts).strip()
                truncated = is_length_finish_reason(finish_reason)
                if truncated and not answer:
                    answer = EMPTY_TRUNCATED_ANSWER_FALLBACK
                if not answer and chat.final_refs:
                    answer = _refs_fallback_answer(chat)
                    if chat.token_sink is not None:
                        chat.token_sink(answer, done=False)
                    if chat.event_bus is not None:
                        chat.event_bus.emit("answer", content=answer, done=False)

                chat.chat_response = answer
                if chat.token_sink is not None:
                    chat.token_sink("", done=True)
                if chat.event_bus is not None:
                    chat.event_bus.emit("answer", content="", done=True)
            else:
                resp = chat_model.chat(
                    messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
                answer = (
                    ((resp.get("choices") or [{}])[0].get("message") or {}).get(
                        "content"
                    )
                    or ""
                ).strip()
                if not answer and chat.final_refs:
                    answer = _refs_fallback_answer(chat)
                chat.chat_response = answer
        except Exception as exc:
            return PluginError(str(exc), "model_call_failed", err=exc)
        return next_fn()
