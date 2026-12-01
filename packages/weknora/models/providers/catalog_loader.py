"""加载 WeKnora 官方 models.generated.json 完整模型目录。"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

_LOCK = threading.Lock()
_CACHE: dict[str, list[dict[str, Any]]] | None = None


def _data_path() -> Path:
    return Path(__file__).resolve().parents[1] / "data" / "models.generated.json"


def load_generated_catalog(force: bool = False) -> dict[str, list[dict[str, Any]]]:
    """返回 provider_id -> ModelSpec 列表（完整副本）。"""
    global _CACHE
    with _LOCK:
        if _CACHE is not None and not force:
            return {k: [dict(x) for x in v] for k, v in _CACHE.items()}
        path = _data_path()
        if not path.is_file():
            _CACHE = {}
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        if int(data.get("version") or 0) != 1:
            raise ValueError("unsupported generated model catalog version")
        providers = data.get("providers") or {}
        if not isinstance(providers, dict):
            raise ValueError("invalid generated model catalog providers")
        _CACHE = {
            str(pid): [dict(item) for item in (entries or []) if isinstance(item, dict)]
            for pid, entries in providers.items()
        }
        return {k: [dict(x) for x in v] for k, v in _CACHE.items()}


def models_for_provider(provider_id: str) -> list[dict[str, Any]]:
    catalog = load_generated_catalog()
    return [dict(x) for x in catalog.get(provider_id, [])]
