"""视觉模型：OpenAI 多模态或本地桩。"""

from __future__ import annotations

from typing import Any

from weknora.models.runtime.chat import ChatClient
from weknora.models.runtime.config import RuntimeConfig


class VLMClient:
    def __init__(self, cfg: RuntimeConfig):
        self.cfg = cfg
        self._chat = ChatClient(cfg)

    def predict(self, prompt: str, *, image_urls: list[str] | None = None) -> dict[str, Any]:
        if self.cfg.source == "local" or not self.cfg.base_url:
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": f"[local-vlm] {prompt[:200]}",
                        }
                    }
                ]
            }
        content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        for u in image_urls or []:
            content.append({"type": "image_url", "image_url": {"url": u}})
        return self._chat.chat([{"role": "user", "content": content}])
