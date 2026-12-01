"""按模型行构造运行时客户端。"""

from __future__ import annotations

from typing import Any

from weknora.models.runtime.asr import ASRClient
from weknora.models.runtime.chat import ChatClient
from weknora.models.runtime.config import ConfigFromModel, RuntimeConfig
from weknora.models.runtime.embedding import Embedder
from weknora.models.runtime.rerank import Reranker
from weknora.models.runtime.vlm import VLMClient


def _cfg(row_or_cfg: Any) -> RuntimeConfig:
    if isinstance(row_or_cfg, RuntimeConfig):
        return row_or_cfg
    return ConfigFromModel(row_or_cfg)


def get_chat(row_or_cfg: Any) -> ChatClient:
    return ChatClient(_cfg(row_or_cfg))


def get_embedder(row_or_cfg: Any) -> Embedder:
    return Embedder(_cfg(row_or_cfg))


def get_reranker(row_or_cfg: Any) -> Reranker:
    return Reranker(_cfg(row_or_cfg))


def get_vlm(row_or_cfg: Any) -> VLMClient:
    return VLMClient(_cfg(row_or_cfg))


def get_asr(row_or_cfg: Any) -> ASRClient:
    return ASRClient(_cfg(row_or_cfg))
