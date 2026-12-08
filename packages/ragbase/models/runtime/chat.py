"""对话模型：OpenAI 兼容 chat/completions；local-summary 本地桩。"""

from __future__ import annotations

import time
from typing import Any, Iterator

from ragbase.logger.llm_logger import log_llm_exchange
from ragbase.models.runtime.config import RuntimeConfig
from ragbase.models.runtime.http_util import iter_sse_json, post_json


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
        purpose = str(kwargs.get("purpose") or "ragbase_chat")
        model = f"{self.cfg.provider or 'openai'}:{self.cfg.model_name}"
        started = time.time()
        error = ""
        resp: dict[str, Any] | None = None
        try:
            if self._is_local():
                resp = {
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
                return resp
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
            resp = post_json(
                url,
                body,
                api_key=self.cfg.api_key,
                headers=self.cfg.custom_headers,
                timeout=float(kwargs.get("timeout") or 60),
            )
            return resp
        except Exception as exc:  # noqa: BLE001
            error = str(exc)
            raise
        finally:
            log_llm_exchange(
                call_type="RagbaseChat",
                model=model,
                messages=messages,
                response=resp,
                duration=time.time() - started,
                error=error,
                purpose=purpose,
                extra={
                    "temperature": kwargs.get("temperature"),
                    "max_tokens": kwargs.get("max_tokens"),
                    "local": self._is_local(),
                },
            )

    def chat_stream(
        self, messages: list[dict[str, Any]], **kwargs: Any
    ) -> Iterator[dict[str, Any]]:
        """对照 ChatStream：产出 {content, done, finish_reason}。结束时打印完整输入输出。"""
        purpose = str(kwargs.get("purpose") or "ragbase_chat_stream")
        model = f"{self.cfg.provider or 'openai'}:{self.cfg.model_name}"
        started = time.time()
        collected: list[str] = []
        error = ""
        finish = ""
        try:
            if self._is_local():
                text = self._local_answer(messages)
                # 本地也按小段吐出，便于下游 SSE 测流式路径
                step = max(8, len(text) // 4 or 1)
                for i in range(0, len(text), step):
                    piece = text[i : i + step]
                    collected.append(piece)
                    yield {
                        "content": piece,
                        "done": False,
                        "finish_reason": "",
                    }
                finish = "stop"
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
                    collected.append(content)
                    yield {"content": content, "done": False, "finish_reason": reason}
                if reason:
                    break
            yield {"content": "", "done": True, "finish_reason": finish or "stop"}
        except Exception as exc:  # noqa: BLE001
            error = str(exc)
            raise
        finally:
            full = "".join(collected)
            log_llm_exchange(
                call_type="RagbaseChatStream",
                model=model,
                messages=messages,
                response={
                    "choices": [
                        {
                            "message": {"role": "assistant", "content": full},
                            "finish_reason": finish or "stop",
                        }
                    ]
                },
                duration=time.time() - started,
                error=error,
                purpose=purpose,
                extra={"stream": True, "chars": len(full)},
            )
