"""从 YAML 加载内置智能体与类型预设。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from weknora.agent.types import ensure_defaults

_DATA = Path(__file__).resolve().parent / "data"


def _load_yaml(name: str) -> Any:
    path = _DATA / name
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


@lru_cache(maxsize=1)
def load_builtin_agents_raw() -> list[dict[str, Any]]:
    data = _load_yaml("builtin_agents.yaml")
    return list(data.get("builtin_agents") or [])


@lru_cache(maxsize=1)
def load_type_presets_raw() -> list[dict[str, Any]]:
    data = _load_yaml("agent_type_presets.yaml")
    return list(data.get("agent_type_presets") or [])


# 列表页展示的内置 ID（与 Go builtinAgentIDsOrdered 对齐的 Scope A 子集）
LISTED_BUILTIN_IDS = (
    "builtin-quick-answer",
    "builtin-smart-reasoning",
)


def _pick_i18n(i18n: dict[str, Any], locale: str = "zh-CN") -> dict[str, str]:
    if not isinstance(i18n, dict):
        return {"name": "", "description": ""}
    block = i18n.get(locale) or i18n.get("default") or next(iter(i18n.values()), {})
    if not isinstance(block, dict):
        return {"name": "", "description": ""}
    return {
        "name": str(block.get("name") or ""),
        "description": str(block.get("description") or ""),
    }


def builtin_agent_dict(
    entry: dict[str, Any],
    *,
    tenant_id: int = 1,
    locale: str = "zh-CN",
    now: str = "",
) -> dict[str, Any]:
    loc = _pick_i18n(entry.get("i18n") or {}, locale)
    cfg = ensure_defaults(entry.get("config") or {})
    # Scope A 本地默认模型，避免编辑器提示未就绪
    if not cfg.get("model_id"):
        cfg["model_id"] = "local-summary"
    if cfg.get("agent_mode") == "smart-reasoning" and not cfg.get("rerank_model_id"):
        cfg["rerank_model_id"] = "local-rerank"
    return {
        "id": str(entry.get("id") or ""),
        "name": loc["name"] or str(entry.get("id") or ""),
        "description": loc["description"],
        "avatar": str(entry.get("avatar") or ""),
        "is_builtin": True,
        "tenant_id": tenant_id,
        "created_by": "system",
        "creator_name": "system",
        "config": cfg,
        "created_at": now,
        "updated_at": now,
    }


def list_builtin_agents(
    *,
    tenant_id: int = 1,
    locale: str = "zh-CN",
    now: str = "",
    listed_only: bool = True,
) -> list[dict[str, Any]]:
    rows = []
    for entry in load_builtin_agents_raw():
        aid = str(entry.get("id") or "")
        if listed_only and aid not in LISTED_BUILTIN_IDS:
            continue
        rows.append(builtin_agent_dict(entry, tenant_id=tenant_id, locale=locale, now=now))
    # 固定顺序
    order = {aid: i for i, aid in enumerate(LISTED_BUILTIN_IDS)}
    rows.sort(key=lambda r: order.get(r["id"], 99))
    return rows


def get_builtin_agent(
    agent_id: str,
    *,
    tenant_id: int = 1,
    locale: str = "zh-CN",
    now: str = "",
) -> dict[str, Any] | None:
    for entry in load_builtin_agents_raw():
        if str(entry.get("id") or "") == agent_id:
            return builtin_agent_dict(
                entry, tenant_id=tenant_id, locale=locale, now=now
            )
    return None


def list_type_presets() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for p in load_type_presets_raw():
        item = {
            "id": p.get("id"),
            "i18n": p.get("i18n") or {},
        }
        if p.get("config") is not None:
            item["config"] = p.get("config")
        if p.get("kb_filter") is not None:
            item["kb_filter"] = p.get("kb_filter")
        out.append(item)
    # 自定义类型：无预设
    if not any(x.get("id") == "custom" for x in out):
        out.append(
            {
                "id": "custom",
                "i18n": {
                    "zh-CN": {"label": "自定义", "description": "不应用预设，完全自行配置"},
                    "default": {"label": "Custom", "description": "No preset; full control"},
                },
            }
        )
    return out
