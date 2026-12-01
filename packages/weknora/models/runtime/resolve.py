"""模型目录解析：协议、思考等级、上下文窗口。"""

from __future__ import annotations

import fnmatch
from typing import Any

from weknora.models.providers.builtins import get_provider
from weknora.models.providers.catalog_loader import models_for_provider


def _default_api(model_type: str, provider: str) -> str:
    mt = model_type or "KnowledgeQA"
    if mt == "Embedding":
        return "openai-embeddings"
    if mt == "Rerank":
        return "cohere-rerank" if provider == "cohere" else "openai-rerank"
    if mt == "ASR":
        return "openai-transcriptions"
    if provider == "anthropic":
        return "anthropic-messages"
    if provider == "gemini":
        return "google-generative-ai"
    return "openai-completions"


def _match_entry(entries: list[dict[str, Any]], model: str) -> dict[str, Any] | None:
    name = (model or "").strip()
    if not name:
        return None
    for m in entries:
        if str(m.get("id") or "") == name or str(m.get("name") or "") == name:
            return m
    for m in entries:
        pat = str(m.get("match") or "").strip()
        if pat and fnmatch.fnmatch(name.lower(), pat.lower()):
            return m
    return None


def resolve_catalog(
    *,
    provider: str = "",
    model: str = "",
    base_url: str = "",
    model_type: str = "KnowledgeQA",
    spec: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """对齐 GET/POST /models/catalog/resolve。"""
    _ = extra
    pid = (provider or "").strip().lower()
    pdef = get_provider(pid) if pid else None
    if pdef is None and not pid:
        pdef = get_provider("generic")
        pid = "generic"

    entries = list(pdef.models) if pdef else []
    if not entries and pid:
        try:
            from weknora.services.model_catalog import ensure_effective_loaded, get_effective_models

            ensure_effective_loaded(None)
            eff = get_effective_models(pid)
            if eff:
                entries = eff
        except Exception:
            entries = []
    if not entries and pid:
        entries = models_for_provider(pid)

    entry = _match_entry(entries, model)
    cataloged = entry is not None

    api = ""
    if isinstance(spec, dict) and spec.get("api"):
        api = str(spec["api"])
    elif entry and entry.get("api"):
        api = str(entry["api"])
    elif entry and isinstance(entry.get("compat"), dict) and entry["compat"].get("api"):
        api = str(entry["compat"]["api"])
    else:
        api = _default_api(model_type, pid)

    context_window = 0
    max_output_tokens = 0
    thinking_levels: dict[str, Any] = {}
    input_modalities = ["text"]
    reasoning = False
    compat: dict[str, Any] = {}

    if entry:
        context_window = int(entry.get("context_window") or 0)
        max_output_tokens = int(entry.get("max_output_tokens") or 0)
        if entry.get("input"):
            input_modalities = list(entry["input"])
        reasoning = bool(entry.get("reasoning"))
        if entry.get("thinking_levels"):
            thinking_levels = dict(entry["thinking_levels"])
        if isinstance(entry.get("compat"), dict):
            compat = dict(entry["compat"])

    if isinstance(spec, dict):
        if spec.get("context_window"):
            context_window = int(spec["context_window"])
        if spec.get("max_output_tokens"):
            max_output_tokens = int(spec["max_output_tokens"])
        if spec.get("input"):
            input_modalities = list(spec["input"])
        if "reasoning" in spec and spec["reasoning"] is not None:
            reasoning = bool(spec["reasoning"])
        if spec.get("thinking_levels"):
            thinking_levels = dict(spec["thinking_levels"])
        if isinstance(spec.get("compat"), dict):
            compat = {**compat, **dict(spec["compat"])}

    if not context_window and model_type in ("KnowledgeQA", "VLLM"):
        context_window = 200000

    default_url = ""
    if pdef:
        default_url = pdef.default_base_urls.get(model_type) or next(
            iter(pdef.default_base_urls.values()), ""
        )
    eff_url = (base_url or default_url or "").rstrip("/")

    path = "/chat/completions"
    if model_type == "Embedding":
        path = "/embeddings"
    elif model_type == "Rerank":
        path = "/rerank"
    elif model_type == "ASR":
        path = "/audio/transcriptions"

    capabilities: dict[str, Any] = {
        "api": api,
        "protocol": api,
        "context_window": context_window,
        "max_output_tokens": max_output_tokens or None,
        "thinking_levels": thinking_levels or None,
        "reasoning": reasoning,
        "input": input_modalities,
        "cataloged": cataloged,
        "compat": compat or None,
    }
    if model_type == "Embedding" and entry and entry.get("dimension"):
        capabilities["dimension"] = entry["dimension"]

    return {
        "provider": pid or "generic",
        "api": api,
        "remote_model": model,
        "cataloged": cataloged,
        "model": entry or {"id": model, "name": model, "type": model_type},
        "capabilities": {k: v for k, v in capabilities.items() if v is not None},
        "base_url": eff_url,
        "url": f"{eff_url}{path}" if eff_url else path,
    }
