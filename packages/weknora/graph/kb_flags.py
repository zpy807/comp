"""知识库级图谱开关，对齐 KnowledgeBase.IsGraphEnabled + legacy sync。"""

from __future__ import annotations

from typing import Any


def _as_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return dict(value)
    # DTO / ORM 兜底
    if hasattr(value, "to_dict"):
        try:
            d = value.to_dict()
            return dict(d) if isinstance(d, dict) else {}
        except Exception:
            return {}
    return {}


def sync_legacy_graph_flags(
    indexing_strategy: dict[str, Any] | None,
    extract_config: dict[str, Any] | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """读取时：ExtractConfig.enabled → IndexingStrategy.graph_enabled 单向同步。"""
    indexing = dict(indexing_strategy or {})
    extract = dict(extract_config or {})
    if extract.get("enabled") and not indexing.get("graph_enabled"):
        indexing["graph_enabled"] = True
    return indexing, extract


def sync_graph_enabled_to_extract(
    indexing_strategy: dict[str, Any] | None,
    extract_config: dict[str, Any] | None,
) -> dict[str, Any]:
    """写入时：IndexingStrategy.graph_enabled → ExtractConfig.enabled。"""
    indexing = dict(indexing_strategy or {})
    extract = dict(extract_config or {})
    if "graph_enabled" in indexing:
        extract["enabled"] = bool(indexing.get("graph_enabled"))
    return extract


def is_graph_enabled(kb: Any) -> bool:
    """indexing_strategy.graph_enabled AND extract_config.enabled。"""
    if kb is None:
        return False
    if isinstance(kb, dict):
        indexing = _as_dict(kb.get("indexing_strategy"))
        extract = _as_dict(kb.get("extract_config"))
    else:
        indexing = _as_dict(getattr(kb, "indexing_strategy", None))
        extract = _as_dict(getattr(kb, "extract_config", None))
    indexing, extract = sync_legacy_graph_flags(indexing, extract)
    return bool(indexing.get("graph_enabled")) and bool(extract.get("enabled"))


def kb_capabilities(kb: Any) -> dict[str, bool]:
    if kb is None:
        return {
            "vector": False,
            "keyword": False,
            "wiki": False,
            "graph": False,
            "faq": False,
        }
    if isinstance(kb, dict):
        indexing = _as_dict(kb.get("indexing_strategy"))
        kb_type = str(kb.get("type") or "document")
    else:
        indexing = _as_dict(getattr(kb, "indexing_strategy", None))
        kb_type = str(getattr(kb, "type", None) or "document")
    indexing, _ = sync_legacy_graph_flags(
        indexing,
        _as_dict(kb.get("extract_config") if isinstance(kb, dict) else getattr(kb, "extract_config", None)),
    )
    return {
        "vector": bool(indexing.get("vector_enabled", True)),
        "keyword": bool(indexing.get("keyword_enabled", True)),
        "wiki": bool(indexing.get("wiki_enabled")),
        "graph": is_graph_enabled(kb),
        "faq": kb_type == "faq",
    }
