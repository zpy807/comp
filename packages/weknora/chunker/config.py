"""从知识库 chunking_config 字典拼出 SplitterConfig。"""

from __future__ import annotations

from typing import Any

from weknora.chunker.strategy import NormalizeSplitterConfig
from weknora.chunker.types import SplitterConfig


def build_splitter_config_from_chunking(chunking_config: dict[str, Any] | None) -> SplitterConfig:
    """对齐 Go buildSplitterConfigFromChunking：把 KB 配置映射成运行时配置。"""
    cc = chunking_config or {}
    return NormalizeSplitterConfig(
        SplitterConfig(
            chunk_size=int(cc.get("chunk_size") or 0),
            chunk_overlap=int(cc.get("chunk_overlap") or 0)
            if cc.get("chunk_overlap") is not None
            else 0,
            separators=list(cc.get("separators") or []),
            strategy=str(cc.get("strategy") or ""),
            token_limit=int(cc.get("token_limit") or 0),
            languages=list(cc.get("languages") or []),
        )
    )
