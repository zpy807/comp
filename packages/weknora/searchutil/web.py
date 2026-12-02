"""对照 searchutil/conversion.go：WebSearchResult → SearchResult。"""

from __future__ import annotations

from typing import Any


# 对照 types.MatchTypeWebSearch（iota 从 Embedding=0 起第 8 个）
MATCH_TYPE_WEB_SEARCH = 7
CHUNK_TYPE_WEB_SEARCH = "web_search"


def convert_web_search_results(
    web_results: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """把联网搜索条目转成流水线 SearchResult 字典。"""
    out: list[dict[str, Any]] = []
    for i, web in enumerate(web_results or []):
        if not web:
            continue
        url = str(web.get("url") or "").strip()
        chunk_id = url or f"web_search_{i}"
        title = str(web.get("title") or "")
        snippet = str(web.get("snippet") or web.get("description") or "")
        content_extra = str(web.get("content") or "")
        parts = [p for p in (title, snippet, content_extra) if p]
        content = "\n\n".join(parts)
        meta = {
            "url": url,
            "source": str(web.get("source") or ""),
            "title": title,
            "snippet": snippet,
        }
        published = web.get("published_at")
        if published:
            meta["published_at"] = str(published)
        out.append(
            {
                "id": chunk_id,
                "chunk_id": chunk_id,
                "content": content,
                "knowledge_id": chunk_id,
                "knowledge_base_id": "",
                "chunk_index": 0,
                "knowledge_title": title,
                "start_at": 0,
                "end_at": len(content),
                "seq": 1,
                "score": 0.6,
                "match_type": MATCH_TYPE_WEB_SEARCH,
                "metadata": meta,
                "chunk_type": CHUNK_TYPE_WEB_SEARCH,
                "parent_chunk_id": "",
                "knowledge_filename": "",
                "knowledge_source": "web_search",
                "knowledge_channel": "web",
            }
        )
    return out
