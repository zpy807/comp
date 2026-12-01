"""对话模型：OpenAI 兼容 chat/completions；local-summary 本地桩。"""

from __future__ import annotations

from typing import Any

from weknora.models.runtime.config import RuntimeConfig
from weknora.models.runtime.http_util import post_json


class ChatClient:
    def __init__(self, cfg: RuntimeConfig):
        self.cfg = cfg

    def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
        if self.cfg.source == "local" or self.cfg.model_id == "local-summary":
            last = ""
            for m in messages:
                if m.get("role") == "user":
                    last = str(m.get("content") or "")
            return {
                "id": "local-summary",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": f"[local-summary] {last[:500]}",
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
