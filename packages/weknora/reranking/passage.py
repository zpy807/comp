"""对照 reranking/passage.go：给重排模型拼 passage（简化版，不跑全套 Markdown 清洗）。"""

from __future__ import annotations

from typing import Any


CHUNK_TYPE_FAQ = "faq"


def model_passage(hit: dict[str, Any] | None) -> str:
    """对照 ModelPassage：FAQ 用正文；其它类型在正文前加文档标题。"""
    if not hit:
        return ""
    content = str(hit.get("content") or "").strip()
    ctype = str(hit.get("chunk_type") or "").lower()
    if ctype == CHUNK_TYPE_FAQ:
        return content
    title = str(hit.get("knowledge_title") or hit.get("knowledge_filename") or "").strip()
    if title and content:
        return f"{title}\n\n{content}"
    if content:
        return content
    return title


def enriched_passage(hit: dict[str, Any]) -> str:
    """对照 EnrichedPassage：MMR 去重用，默认与 model_passage 相同。"""
    return model_passage(hit)