"""Ragbase 检索引擎 Python 复刻（Repository → KVHybrid → Composite → Registry）。"""

from ragbase.retrieve.composite import CompositeRetrieveEngine
from ragbase.retrieve.factory import CreateRetrieveEngineForKB, get_default_retriever_engines
from ragbase.retrieve.fusion import (
    classify_retrieval_results,
    fuse_or_deduplicate,
    fuse_with_rrf,
    rescale_unbounded_scores,
)
from ragbase.retrieve.kv_hybrid import KVHybridRetrieveEngine
from ragbase.retrieve.memory_engine import MemoryRetrieveEngine
from ragbase.retrieve.normalizer import EngineAwareNormalizer
from ragbase.retrieve.registry import RetrieveEngineRegistry, get_default_registry
from ragbase.retrieve.types import (
    EngineType,
    IndexWithScore,
    RetrievalConfig,
    RetrieveParams,
    RetrieveResult,
    RetrieverType,
)
from ragbase.retrieve.engines.base import ConfigError

__all__ = [
    "EngineType",
    "RetrieverType",
    "RetrieveParams",
    "IndexWithScore",
    "RetrieveResult",
    "RetrievalConfig",
    "KVHybridRetrieveEngine",
    "CompositeRetrieveEngine",
    "RetrieveEngineRegistry",
    "get_default_registry",
    "MemoryRetrieveEngine",
    "EngineAwareNormalizer",
    "CreateRetrieveEngineForKB",
    "get_default_retriever_engines",
    "classify_retrieval_results",
    "fuse_or_deduplicate",
    "fuse_with_rrf",
    "rescale_unbounded_scores",
    "ConfigError",
]
