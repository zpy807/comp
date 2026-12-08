"""视觉模型：OpenAI 多模态或本地桩。对照官方 GetChatModel(VLMModelID) 的调用形态。"""

from __future__ import annotations

import json
from typing import Any

from ragbase.models.runtime.chat import ChatClient
from ragbase.models.runtime.config import RuntimeConfig


def build_vision_user_content(text: str, image_urls: list[str] | None = None) -> Any:
    """拼多模态 user content：纯文本或 text + image_url 列表。"""
    urls = [u for u in (image_urls or []) if u]
    if not urls:
        return text
    content: list[dict[str, Any]] = [{"type": "text", "text": text}]
    for u in urls:
        content.append({"type": "image_url", "image_url": {"url": u}})
    return content


class VLMClient:
    def __init__(self, cfg: RuntimeConfig):
        self.cfg = cfg
        self._chat = ChatClient(cfg)

    def _is_local(self) -> bool:
        return self.cfg.source == "local" or not self.cfg.base_url

    def predict(self, prompt: str, *, image_urls: list[str] | None = None) -> dict[str, Any]:
        return self.chat(
            [{"role": "user", "content": build_vision_user_content(prompt, image_urls)}]
        )

    def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
        """与 ChatClient.chat 同形；本地桩返回可解析的 JSON 图像描述。"""
        if self._is_local():
            last = ""
            for m in messages:
                if m.get("role") == "user":
                    c = m.get("content")
                    if isinstance(c, list):
                        for part in c:
                            if isinstance(part, dict) and part.get("type") == "text":
                                last = str(part.get("text") or "")
                                break
                    else:
                        last = str(c or "")
            # 本地也吐结构化 JSON，便于联调路径不依赖远端
            desc = f"[local-vlm] {last[:120]}"
            payload = (
                '{"rewrite_query":"图中内容是什么","intent":"image_only",'
                f'"image_description":{json.dumps(desc, ensure_ascii=False)}}}'
            )
            return {
                "choices": [{"message": {"role": "assistant", "content": payload}}]
            }
        return self._chat.chat(messages, **kwargs)
