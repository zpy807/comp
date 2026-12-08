"""重排模型：OpenAI-ish /rerank 或 Cohere；local-rerank 按原文顺序给分。"""

from __future__ import annotations

from typing import Any

from ragbase.models.runtime.config import RuntimeConfig
from ragbase.models.runtime.http_util import post_json


class Reranker:
    def __init__(self, cfg: RuntimeConfig):
        self.cfg = cfg

    def rerank(self, query: str, documents: list[str], top_n: int | None = None) -> list[dict[str, Any]]:
        if self.cfg.source == "local" or self.cfg.model_id == "local-rerank":
            rows = [
                {"index": i, "relevance_score": 1.0 - i * 1e-6, "document": d}
                for i, d in enumerate(documents)
            ]
            if top_n is not None:
                rows = rows[:top_n]
            return rows
        base = self.cfg.base_url.rstrip("/")
        if not base:
            raise ValueError("base_url required for remote rerank")
        provider = (self.cfg.provider or "").lower()
        if provider == "cohere" or "/v2" in base:
            url = base if base.endswith("/rerank") else f"{base}/rerank"
            body: dict[str, Any] = {
                "model": self.cfg.model_name,
                "query": query,
                "documents": documents,
            }
        else:
            url = base if base.endswith("/rerank") else f"{base}/rerank"
            body = {
                "model": self.cfg.model_name,
                "query": query,
                "documents": documents,
            }
        if top_n is not None:
            body["top_n"] = top_n
        data = post_json(url, body, api_key=self.cfg.api_key, headers=self.cfg.custom_headers)
        results = data.get("results") or data.get("data") or []
        out = []
        for it in results:
            idx = int(it.get("index") if it.get("index") is not None else it.get("document_index") or 0)
            score = float(it.get("relevance_score") if it.get("relevance_score") is not None else it.get("score") or 0)
            doc = documents[idx] if 0 <= idx < len(documents) else ""
            out.append({"index": idx, "relevance_score": score, "document": doc})
        return out
