# -*- coding: utf-8 -*-
"""职责审核用的远程大模型客户端（OpenAI 兼容 chat/completions）。"""

from __future__ import annotations

import json
import os
from typing import Any

from common.adapters import NullLlmClient
from weknora.models.runtime.config import RuntimeConfig
from weknora.models.runtime.http_util import post_json


def duty_llm_enabled() -> bool:
    return os.getenv("DUTY_LLM_ENABLED", "1") in {"1", "true", "True"}


def hard_rule_fallback_enabled() -> bool:
    return os.getenv("DUTY_HARD_RULE_FALLBACK", "1") in {"1", "true", "True"}


def audit_agent_mode() -> str:
    """
    agent | mock | auto
    auto：有密钥走真实模型，无密钥走 mock（便于本地/CI 评测）。
    """
    return (os.getenv("DUTY_AUDIT_AGENT_MODE") or "auto").strip().lower()


def resolve_runtime_config() -> RuntimeConfig | None:
    """优先环境变量；没有密钥则返回 None。"""
    api_key = (
        os.getenv("DUTY_LLM_API_KEY")
        or os.getenv("DEEPSEEK_API_KEY")
        or os.getenv("SILICONFLOW_API_KEY")
        or ""
    ).strip()
    if not api_key:
        return None
    base = (
        os.getenv("DUTY_LLM_BASE_URL")
        or os.getenv("DEEPSEEK_BASE_URL")
        or "https://api.deepseek.com/v1"
    ).rstrip("/")
    model = os.getenv("DUTY_LLM_MODEL") or "deepseek-chat"
    return RuntimeConfig(
        model_id="duty-remote",
        model_name=model,
        model_type="KnowledgeQA",
        source="remote",
        base_url=base,
        api_key=api_key,
        provider=os.getenv("DUTY_LLM_PROVIDER") or "openai-compatible",
    )


class OpenAICompatibleDutyClient:
    """实现 suggest + chat（可带 tools）。"""

    def __init__(self, cfg: RuntimeConfig, *, timeout: float = 90.0):
        self.cfg = cfg
        self.timeout = float(os.getenv("DUTY_LLM_TIMEOUT") or timeout)

    @property
    def model_version(self) -> str:
        return f"{self.cfg.provider}:{self.cfg.model_name}"

    def suggest(self, prompt: str) -> str:
        resp = self.chat(
            [{"role": "user", "content": prompt or ""}],
            temperature=0.2,
            max_tokens=512,
        )
        msg = ((resp.get("choices") or [{}])[0].get("message") or {})
        return str(msg.get("content") or "").strip()

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        tool_choice: str | dict | None = None,
    ) -> dict[str, Any]:
        base = self.cfg.base_url.rstrip("/")
        if not base:
            raise ValueError("DUTY_LLM_BASE_URL / base_url 未配置")
        url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
        body: dict[str, Any] = {
            "model": self.cfg.model_name,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        elif self.cfg.max_output_tokens:
            body["max_tokens"] = int(self.cfg.max_output_tokens)
        if tools:
            body["tools"] = tools
            body["tool_choice"] = tool_choice or "auto"
        return post_json(
            url,
            body,
            api_key=self.cfg.api_key,
            headers=self.cfg.custom_headers,
            timeout=self.timeout,
        )


class MockDutyLlmClient:
    """
    无远程密钥时的智能体模拟：不真正调模型，由 audit_agent 走 mock 回合。
    suggest 仍给占位文案。
    """

    model_version = "mock:audit-agent"

    def suggest(self, prompt: str) -> str:
        return "【模拟模型】请结合证据人工确认；本条为联调占位建议。"

    def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
        # audit_agent 在 mock 模式不会依赖 chat 内容；保留可调用接口
        return {
            "id": "mock",
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "MOCK_FINISH",
                    }
                }
            ],
        }


def get_duty_chat_client() -> OpenAICompatibleDutyClient | MockDutyLlmClient | NullLlmClient:
    """
    联审智能体用的客户端。
    - DUTY_LLM_ENABLED=0 → NullLlmClient（随后硬规则兜底）
    - mock → MockDutyLlmClient
    - agent + 有密钥 → OpenAICompatibleDutyClient
    - agent + 无密钥 → NullLlmClient（硬规则兜底）
    - auto → 有密钥用远程，否则 mock
    """
    if not duty_llm_enabled():
        return NullLlmClient()
    mode = audit_agent_mode()
    cfg = resolve_runtime_config()
    if mode == "mock":
        return MockDutyLlmClient()
    if mode == "agent":
        if cfg is None:
            return NullLlmClient()
        return OpenAICompatibleDutyClient(cfg)
    # auto
    if cfg is not None:
        return OpenAICompatibleDutyClient(cfg)
    return MockDutyLlmClient()


def message_content(resp: dict[str, Any]) -> str:
    msg = ((resp.get("choices") or [{}])[0].get("message") or {})
    return str(msg.get("content") or "")


def message_tool_calls(resp: dict[str, Any]) -> list[dict[str, Any]]:
    msg = ((resp.get("choices") or [{}])[0].get("message") or {})
    raw = msg.get("tool_calls") or []
    out: list[dict[str, Any]] = []
    for tc in raw:
        fn = tc.get("function") or {}
        name = fn.get("name") or ""
        args_raw = fn.get("arguments") or "{}"
        try:
            args = json.loads(args_raw) if isinstance(args_raw, str) else dict(args_raw or {})
        except json.JSONDecodeError:
            args = {"_raw": args_raw}
        out.append(
            {
                "id": tc.get("id") or name,
                "name": name,
                "arguments": args,
            }
        )
    return out
