"""WeKnora 检索引擎 Python 复刻（Repository → KVHybrid → Composite → Registry）。"""

from weknora.retrieve.composite import CompositeRetrieveEngine
from weknora.retrieve.factory import CreateRetrieveEngineForKB, get_default_retriever_engines
from weknora.retrieve.fusion import (
    classify_retrieval_results,
    fuse_or_deduplicate,
    fuse_with_rrf,
    rescale_unbounded_scores,
)
from weknora.retrieve.kv_hybrid import KVHybridRetrieveEngine
from weknora.retrieve.memory_engine import MemoryRetrieveEngine
from weknora.retrieve.normalizer import EngineAwareNormalizer
from weknora.retrieve.registry import RetrieveEngineRegistry, get_default_registry
from weknora.retrieve.types import (
    EngineType,
    IndexWithScore,
    RetrievalConfig,
    RetrieveParams,
    RetrieveResult,
    RetrieverType,
)
from weknora.retrieve.engines.base import ConfigError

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
