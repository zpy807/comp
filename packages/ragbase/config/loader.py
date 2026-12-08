"""读取可选 config/config.yaml + 环境变量覆盖。"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class AppConfig:
    model_max_concurrency: int = 0
    builtin_models_config: str = ""
    models_config: str = ""
    ollama_base_url: str = "http://127.0.0.1:11434"
    aes_key_configured: bool = False
    raw: dict[str, Any] = field(default_factory=dict)


_CONFIG: AppConfig | None = None


def _find_config_yaml() -> Path | None:
    env = (os.getenv("RAGBASE_CONFIG") or "").strip()
    if env and Path(env).is_file():
        return Path(env)
    # 仓库根 / 包旁 / cwd
    candidates = [
        Path.cwd() / "config" / "config.yaml",
        Path(__file__).resolve().parents[3] / "config" / "config.yaml",
        Path(__file__).resolve().parent / "data" / "config.yaml",
    ]
    for p in candidates:
        if p.is_file():
            return p
    return None


def load_app_config(config_dir: str | Path | None = None) -> AppConfig:
    raw: dict[str, Any] = {}
    path = None
    if config_dir:
        cand = Path(config_dir) / "config.yaml"
        if cand.is_file():
            path = cand
    if path is None:
        path = _find_config_yaml()
    if path is not None:
        try:
            import yaml  # type: ignore

            loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if isinstance(loaded, dict):
                raw = loaded
        except Exception:
            raw = {}

    models_section = raw.get("models") if isinstance(raw.get("models"), dict) else {}
    max_conc = int(
        os.getenv("MODEL_MAX_CONCURRENCY")
        or models_section.get("max_concurrency")
        or raw.get("model_max_concurrency")
        or 0
    )
    builtin = (
        os.getenv("BUILTIN_MODELS_CONFIG")
        or ""
    ).strip()
    models_cfg = (os.getenv("MODELS_CONFIG") or "").strip()
    ollama = (
        os.getenv("OLLAMA_BASE_URL") or raw.get("ollama_base_url") or "http://127.0.0.1:11434"
    )
    aes = bool((os.getenv("SYSTEM_AES_KEY") or os.getenv("RAGBASE_AES_KEY") or "").strip())
    cfg = AppConfig(
        model_max_concurrency=max_conc,
        builtin_models_config=builtin,
        models_config=models_cfg,
        ollama_base_url=str(ollama).rstrip("/"),
        aes_key_configured=aes,
        raw=raw,
    )
    global _CONFIG
    _CONFIG = cfg
    return cfg


def get_app_config() -> AppConfig:
    global _CONFIG
    if _CONFIG is None:
        return load_app_config()
    return _CONFIG
