"""向量模型：OpenAI embeddings；local-embedding 用 bag_embedding。"""

from __future__ import annotations

from typing import Any

from weknora.models.runtime.config import RuntimeConfig
from weknora.models.runtime.http_util import post_json
from weknora.services.util import bag_embedding


class Embedder:
    def __init__(self, cfg: RuntimeConfig):
        self.cfg = cfg

    def embed(self, texts: list[str] | str) -> list[list[float]]:
        if isinstance(texts, str):
            texts = [texts]
        if self.cfg.source == "local" or self.cfg.model_id == "local-embedding":
            dim = int((self.cfg.embedding_parameters or {}).get("dimension") or 64)
            return [bag_embedding(t, dim=dim) for t in texts]
        base = self.cfg.base_url.rstrip("/")
        if not base:
            raise ValueError("base_url required for remote embedding")
        url = base if base.endswith("/embeddings") else f"{base}/embeddings"
        body: dict[str, Any] = {"model": self.cfg.model_name, "input": texts}
        dim = int((self.cfg.embedding_parameters or {}).get("dimension") or 0)
        if dim and (self.cfg.embedding_parameters or {}).get("supports_dimension_override"):
            body["dimensions"] = dim
        data = post_json(url, body, api_key=self.cfg.api_key, headers=self.cfg.custom_headers)
        items = data.get("data") or []
        items = sorted(items, key=lambda x: int(x.get("index") or 0))
        return [list(it.get("embedding") or []) for it in items]
