"""检索诊断节点摘要：压缩 top 结果，避免全文进 Langfuse。"""

from __future__ import annotations

from typing import Any


def _preview(text: str, n: int = 160) -> str:
    t = (text or "").replace("\n", " ").strip()
    return t if len(t) <= n else t[: n - 1] + "…"


def SummarizeSearchResults(results: list[Any], *, limit: int = 25) -> list[dict[str, Any]]:
    out = []
    for i, r in enumerate(results[:limit]):
        if isinstance(r, dict):
            out.append(
                {
                    "rank": i + 1,
                    "chunk_id": r.get("chunk_id") or r.get("id") or "",
                    "score": r.get("score") or r.get("rrf_score") or 0,
                    "preview": _preview(str(r.get("content") or r.get("text") or "")),
                }
            )
        else:
            out.append(
                {
                    "rank": i + 1,
                    "chunk_id": getattr(r, "chunk_id", "") or getattr(r, "id", ""),
                    "score": getattr(r, "score", 0),
                    "preview": _preview(str(getattr(r, "content", "") or "")),
                }
            )
    return out


def SummarizeRetrieveOutput(hits: list[Any], *, kind: str = "vector") -> dict[str, Any]:
    return {
        "observation_kind": "diagnostic",
        "kind": kind,
        "total": len(hits or []),
        "samples": SummarizeSearchResults(hits or []),
    }
