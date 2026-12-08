"""对照 Ragbase config.yaml conversation 段 + ConversationConfig。"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class SummaryConfigData:
    temperature: float = 0.3
    max_completion_tokens: int = 1024
    no_match_prefix: str = "<think>\n</think>\nNO_MATCH"
    prompt: str = ""
    prompt_id: str = "default_kb"
    context_template: str = ""
    context_template_id: str = "default_context"


@dataclass
class ConversationConfig:
    max_rounds: int = 5
    keyword_threshold: float = 0.3
    embedding_top_k: int = 30
    vector_threshold: float = 0.2
    rerank_threshold: float = 0.3
    rerank_top_k: int = 30
    fallback_strategy: str = "model"
    fallback_response: str = "Sorry, I am unable to answer this question."
    fallback_prompt: str = ""
    fallback_prompt_id: str = "default_fallback_prompt"
    enable_rewrite: bool = True
    enable_query_expansion: bool = True
    enable_rerank: bool = True
    rewrite_prompt_system: str = ""
    rewrite_prompt_user: str = ""
    rewrite_prompt_id: str = "default_rewrite"
    intent_system_prompts: dict[str, str] = field(default_factory=dict)
    summary: SummaryConfigData = field(default_factory=SummaryConfigData)


_CONV: ConversationConfig | None = None


def _config_candidates() -> list[Path]:
    env = (os.getenv("RAGBASE_CONFIG") or "").strip()
    out: list[Path] = []
    if env:
        out.append(Path(env))
    root = Path(__file__).resolve().parents[3]
    out.extend(
        [
            Path.cwd() / "config" / "config.yaml",
            Path.cwd() / "config" / "ragbase.config.yaml",
            root / "config" / "config.yaml",
            root / "config" / "ragbase.config.yaml",
            root / "config" / "ragbase.config.yaml.example",
            # 可直接对照官方仓
            Path(r"D:\project\Ragbase\config\config.yaml"),
        ]
    )
    return out


def _parse_summary(raw: dict[str, Any]) -> SummaryConfigData:
    s = SummaryConfigData()
    if not isinstance(raw, dict):
        return s
    if raw.get("temperature") is not None:
        s.temperature = float(raw["temperature"])
    if raw.get("max_completion_tokens") is not None:
        s.max_completion_tokens = int(raw["max_completion_tokens"])
    if raw.get("no_match_prefix") is not None:
        s.no_match_prefix = str(raw["no_match_prefix"])
    if raw.get("prompt"):
        s.prompt = str(raw["prompt"])
    if raw.get("prompt_id"):
        s.prompt_id = str(raw["prompt_id"])
    if raw.get("context_template"):
        s.context_template = str(raw["context_template"])
    if raw.get("context_template_id"):
        s.context_template_id = str(raw["context_template_id"])
    return s


def _backfill_prompt_ids(cfg: ConversationConfig) -> None:
    """对照 backfillConversationDefaults：xxx_id → 正文。"""
    from ragbase.config.prompt_templates import (
        find_template_by_id,
        resolve_context_template,
        resolve_fallback_prompt,
        resolve_template_content,
    )

    if not (cfg.fallback_prompt or "").strip():
        cfg.fallback_prompt = resolve_fallback_prompt(
            template_id=cfg.fallback_prompt_id or "default_fallback_prompt"
        )

    if not (cfg.rewrite_prompt_system or "").strip() and (cfg.rewrite_prompt_id or "").strip():
        tmpl = find_template_by_id(cfg.rewrite_prompt_id)
        if tmpl is not None:
            cfg.rewrite_prompt_system = tmpl.content
            cfg.rewrite_prompt_user = tmpl.user

    if not (cfg.summary.context_template or "").strip():
        cfg.summary.context_template = resolve_context_template(
            template_id=cfg.summary.context_template_id or "default_context"
        )

    if not (cfg.summary.prompt or "").strip() and (cfg.summary.prompt_id or "").strip():
        cfg.summary.prompt = resolve_template_content(template_id=cfg.summary.prompt_id)


def load_conversation_config(force: bool = False) -> ConversationConfig:
    """从 YAML conversation 段加载；缺文件则用官方同款默认值。"""
    global _CONV
    if _CONV is not None and not force:
        return _CONV

    cfg = ConversationConfig()
    raw_conv: dict[str, Any] = {}
    for path in _config_candidates():
        if not path.is_file():
            continue
        try:
            import yaml  # type: ignore

            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if isinstance(data, dict) and isinstance(data.get("conversation"), dict):
                raw_conv = data["conversation"]
                break
        except Exception:
            continue

    if raw_conv:
        for key in (
            "max_rounds",
            "keyword_threshold",
            "embedding_top_k",
            "vector_threshold",
            "rerank_threshold",
            "rerank_top_k",
            "fallback_strategy",
            "fallback_response",
            "fallback_prompt",
            "fallback_prompt_id",
            "enable_rewrite",
            "enable_query_expansion",
            "enable_rerank",
            "rewrite_prompt_id",
        ):
            if key in raw_conv and raw_conv[key] is not None:
                setattr(cfg, key, type(getattr(cfg, key))(raw_conv[key]))
        cfg.summary = _parse_summary(raw_conv.get("summary") or {})
        # 与官方一致：空策略回落 fixed
        if not str(cfg.fallback_strategy or "").strip():
            cfg.fallback_strategy = "fixed"

    _backfill_prompt_ids(cfg)
    try:
        from ragbase.config.prompt_templates import load_intent_system_prompts

        prompts = load_intent_system_prompts()
        if prompts:
            cfg.intent_system_prompts = dict(prompts)
    except Exception:
        pass
    _CONV = cfg
    return cfg


def reset_conversation_config_for_tests() -> None:
    global _CONV
    _CONV = None
