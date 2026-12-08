# -*- coding: utf-8 -*-
"""职责审核用的远程大模型客户端（OpenAI 兼容 chat/completions）。"""

from __future__ import annotations

import json
import os
import time
from typing import Any

from common.adapters import NullLlmClient
from ragbase.logger.llm_logger import log_llm_exchange
from ragbase.models.runtime.config import RuntimeConfig
from ragbase.models.runtime.http_util import post_json


def duty_llm_enabled() -> bool:
    return os.getenv("DUTY_LLM_ENABLED", "1") in {"1", "true", "True"}


def hard_rule_fallback_enabled() -> bool:
    return os.getenv("DUTY_HARD_RULE_FALLBACK", "1") in {"1", "true", "True"}


def hard_rule_assist_enabled() -> bool:
    """
    是否允许硬规则补漏 / run_hard_rule_assist。
    默认关闭：联审以大模型主判，避免悄悄用硬规则“补全”结果。
    需要时设 DUTY_HARD_RULE_ASSIST=1。
    """
    return os.getenv("DUTY_HARD_RULE_ASSIST", "0") in {"1", "true", "True"}


def coverage_finding_limit() -> int:
    """
    覆盖缺口逐条入库上限。超出则合并成 1 条汇总，避免权力清单数百项把待审队列撑爆。
    设为 0 表示不限制（全部逐条入库）。
    """
    raw = (os.getenv("DUTY_COVERAGE_FINDING_LIMIT") or "25").strip()
    try:
        return max(0, int(raw))
    except ValueError:
        return 25


def audit_agent_mode() -> str:
    """
    agent | mock | auto
    auto：有密钥走真实模型，无密钥走 mock（便于本地/CI 评测）。
    """
    return (os.getenv("DUTY_AUDIT_AGENT_MODE") or "auto").strip().lower()


def resolve_runtime_config() -> RuntimeConfig | None:
    """优先环境变量；没有密钥则返回 None。两家都配时用 DeepSeek，地址跟所选厂家走。"""
    duty_key = (os.getenv("DUTY_LLM_API_KEY") or "").strip()
    deepseek_key = (os.getenv("DEEPSEEK_API_KEY") or "").strip()
    silicon_key = (os.getenv("SILICONFLOW_API_KEY") or "").strip()
    if duty_key:
        api_key = duty_key
        base = (
            os.getenv("DUTY_LLM_BASE_URL")
            or os.getenv("DEEPSEEK_BASE_URL")
            or "https://api.deepseek.com/v1"
        )
        model = os.getenv("DUTY_LLM_MODEL") or "deepseek-chat"
    elif deepseek_key:
        api_key = deepseek_key
        base = os.getenv("DEEPSEEK_BASE_URL") or "https://api.deepseek.com/v1"
        model = os.getenv("DUTY_LLM_MODEL") or "deepseek-chat"
    elif silicon_key:
        api_key = silicon_key
        base = os.getenv("SILICONFLOW_BASE_URL") or "https://api.siliconflow.cn/v1"
        model = os.getenv("SILICONFLOW_MODEL") or "deepseek-ai/DeepSeek-V3"
    else:
        return None
    return RuntimeConfig(
        model_id="duty-remote",
        model_name=model,
        model_type="KnowledgeQA",
        source="remote",
        base_url=base.rstrip("/"),
        api_key=api_key,
        provider=os.getenv("DUTY_LLM_PROVIDER") or "openai-compatible",
    )


class OpenAICompatibleDutyClient:
    """实现 suggest + chat（可带 tools）。每次调用打印完整输入输出。"""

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
            purpose="duty_suggest",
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
        purpose: str = "duty_chat",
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

        started = time.time()
        error = ""
        resp: dict[str, Any] | None = None
        try:
            resp = post_json(
                url,
                body,
                api_key=self.cfg.api_key,
                headers=self.cfg.custom_headers,
                timeout=self.timeout,
            )
            return resp
        except Exception as exc:  # noqa: BLE001
            error = str(exc)
            raise
        finally:
            log_llm_exchange(
                call_type="DutyChat",
                model=self.model_version,
                messages=messages,
                tools=tools,
                response=resp,
                duration=time.time() - started,
                error=error,
                purpose=purpose,
                extra={
                    "url": url,
                    "temperature": temperature,
                    "max_tokens": body.get("max_tokens"),
                    "tool_choice": tool_choice,
                    "message_count": len(messages or []),
                },
            )


class MockDutyLlmClient:
    """
    无远程密钥时的智能体模拟：不真正调模型，由 audit_agent 走 mock 回合。
    suggest 仍给占位文案。
    """

    model_version = "mock:audit-agent"

    def suggest(self, prompt: str) -> str:
        out = "【模拟模型】请结合证据人工确认；本条为联调占位建议。"
        log_llm_exchange(
            call_type="DutyMockSuggest",
            model=self.model_version,
            messages=[{"role": "user", "content": prompt or ""}],
            response={"choices": [{"message": {"role": "assistant", "content": out}}]},
            purpose="duty_mock_suggest",
        )
        return out

    def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
        # audit_agent 在 mock 模式不会依赖 chat 内容；保留可调用接口
        resp = {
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
        log_llm_exchange(
            call_type="DutyMockChat",
            model=self.model_version,
            messages=messages,
            tools=kwargs.get("tools"),
            response=resp,
            purpose=str(kwargs.get("purpose") or "duty_mock_chat"),
            extra={"kwargs_keys": sorted(kwargs.keys())},
        )
        return resp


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
