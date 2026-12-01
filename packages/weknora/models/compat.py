"""协议兼容覆盖（compat JSON）字段校验，保存时拒绝未知键。"""

from __future__ import annotations

from typing import Any

# 子集：覆盖文档中 openai-completions / embeddings / rerank 常用键
OPENAI_COMPLETIONS_KEYS = {
    "max_tokens_field",
    "thinking_format",
    "thinking_enabled_value",
    "thinking_always_send",
    "thinking_disable_on_non_stream",
    "thinking_budget_field",
    "thinking_budget_excludes_effort",
    "supports_reasoning_effort",
    "reasoning_effort_field",
    "supports_developer_role",
    "supports_store",
    "supports_usage_in_streaming",
    "supports_temperature",
    "fixed_temperature",
    "supports_seed",
    "tool_choice_modes",
    "supports_parallel_tool_calls",
    "supports_response_format",
    "supports_multi_content",
    "replay_reasoning_content",
    "reasoning_fields",
    "tool_call_extra_fields",
    "prompt_cache_key",
    "cache_control_format",
    "prompt_cache_accounting",
    "extra_body",
}

EMBEDDING_KEYS = {
    "api",
    "path",
    "send_encoding_format",
    "dimensions_field",
    "truncate_field",
    "truncate_value",
    "input_type_field",
    "input_type_values",
    "max_batch_size",
    "max_input_chars",
    "accepts_truncate_prompt_tokens",
    "request_timeout_seconds",
    "extra_body",
    "image_field",
    "image_format",
    "image_prompt",
    "text_as_messages",
    "max_image_batch_size",
    "max_image_bytes",
    "image_mime_types",
}

RERANK_KEYS = {
    "path",
    "send_top_n",
    "send_return_documents",
    "score_scale",
    "truncate",
    "max_documents",
    "max_query_chars",
    "max_document_chars",
    "max_request_chars",
    "max_concurrency",
    "accepts_truncate_prompt_tokens",
    "request_timeout_seconds",
    "extra_body",
    "image_field",
    "max_image_batch_size",
    "max_image_bytes",
    "image_mime_types",
}

ASR_KEYS = {
    "api",
    "path",
    "response_format",
    "language_param",
    "max_file_bytes",
    "max_encoded_bytes",
    "formats",
    "request_timeout_seconds",
    "extra_body",
}

# 协议名 → 允许键；未知协议时合并常用集合做宽松校验
_PROTOCOL_KEYS = {
    "openai-completions": OPENAI_COMPLETIONS_KEYS,
    "openai-responses": {
        "supports_developer_role",
        "supports_max_output_tokens",
        "supports_reasoning_summary",
        "supports_encrypted_reasoning",
        "supports_store",
        "supports_temperature",
        "prompt_cache_key",
        "supports_long_cache_retention",
        "supports_parallel_tool_calls",
        "extra_body",
    },
    "openai-embeddings": EMBEDDING_KEYS,
    "cohere-rerank": RERANK_KEYS,
    "openai-transcriptions": ASR_KEYS,
}


def allowed_compat_keys(model_type: str, api: str | None = None) -> set[str]:
    mt = (model_type or "").strip()
    api_name = (api or "").strip().lower()
    if api_name in _PROTOCOL_KEYS:
        return set(_PROTOCOL_KEYS[api_name])
    if mt == "Embedding":
        return set(EMBEDDING_KEYS)
    if mt == "Rerank":
        return set(RERANK_KEYS)
    if mt == "ASR":
        return set(ASR_KEYS)
    # 对话 / 视觉默认按 completions
    return set(OPENAI_COMPLETIONS_KEYS) | set(_PROTOCOL_KEYS["openai-responses"])


def validate_compat(compat: Any, *, model_type: str, api: str | None = None) -> None:
    """校验失败抛 ValueError。"""
    if compat is None:
        return
    if not isinstance(compat, dict):
        raise ValueError("compat must be a JSON object")
    allowed = allowed_compat_keys(model_type, api)
    unknown = [k for k in compat.keys() if k not in allowed]
    if unknown:
        raise ValueError(f"compat has unknown keys: {', '.join(sorted(map(str, unknown)))}")
