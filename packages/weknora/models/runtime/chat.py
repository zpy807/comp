"""对话模型：OpenAI 兼容 chat/completions；local-summary 本地桩。"""

from __future__ import annotations

from typing import Any, Iterator

from weknora.models.runtime.config import RuntimeConfig
from weknora.models.runtime.http_util import iter_sse_json, post_json


class ChatClient:
    def __init__(self, cfg: RuntimeConfig):
        self.cfg = cfg

    def _is_local(self) -> bool:
        return self.cfg.source == "local" or self.cfg.model_id == "local-summary"

    def _local_answer(self, messages: list[dict[str, Any]]) -> str:
        last = ""
        for m in messages:
            if m.get("role") == "user":
                last = str(m.get("content") or "")
        return f"[local-summary] {last[:500]}"

    def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
        if self._is_local():
            return {
                "id": "local-summary",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": self._local_answer(messages),
                        }
                    }
                ],
            }
        base = self.cfg.base_url.rstrip("/")
        if not base:
            raise ValueError("base_url required for remote chat")
        url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
        body: dict[str, Any] = {
            "model": self.cfg.model_name,
            "messages": messages,
        }
        if kwargs.get("temperature") is not None:
            body["temperature"] = kwargs["temperature"]
        if kwargs.get("max_tokens") is not None:
            body["max_tokens"] = kwargs["max_tokens"]
        if kwargs.get("stream"):
            body["stream"] = True
        return post_json(
            url,
            body,
            api_key=self.cfg.api_key,
            headers=self.cfg.custom_headers,
            timeout=float(kwargs.get("timeout") or 60),
        )

    def chat_stream(
        self, messages: list[dict[str, Any]], **kwargs: Any
    ) -> Iterator[dict[str, Any]]:
        """对照 ChatStream：产出 {content, done, finish_reason}。"""
        if self._is_local():
            text = self._local_answer(messages)
            # 本地也按小段吐出，便于下游 SSE 测流式路径
            step = max(8, len(text) // 4 or 1)
            for i in range(0, len(text), step):
                yield {
                    "content": text[i : i + step],
                    "done": False,
                    "finish_reason": "",
                }
            yield {"content": "", "done": True, "finish_reason": "stop"}
            return

        base = self.cfg.base_url.rstrip("/")
        if not base:
            raise ValueError("base_url required for remote chat")
        url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
        body: dict[str, Any] = {
            "model": self.cfg.model_name,
            "messages": messages,
            "stream": True,
        }
        if kwargs.get("temperature") is not None:
            body["temperature"] = kwargs["temperature"]
        if kwargs.get("max_tokens") is not None:
            body["max_tokens"] = kwargs["max_tokens"]

        finish = ""
        for chunk in iter_sse_json(
            url,
            body,
            api_key=self.cfg.api_key,
            headers=self.cfg.custom_headers,
            timeout=float(kwargs.get("timeout") or 120),
        ):
            choices = chunk.get("choices") or []
            if not choices:
                continue
            ch0 = choices[0] or {}
            delta = ch0.get("delta") or {}
            content = str(delta.get("content") or "")
            reason = str(ch0.get("finish_reason") or "")
            if reason:
                finish = reason
            if content:
                yield {"content": content, "done": False, "finish_reason": reason}
            if reason:
                break
        yield {"content": "", "done": True, "finish_reason": finish or "stop"}
