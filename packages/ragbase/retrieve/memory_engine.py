"""兼容入口：MemoryRetrieveEngine = 基于 RagbaseChunk 的 ChunkBackedRetrieveEngine。"""

from __future__ import annotations

from ragbase.retrieve.engines.chunk_backed import ChunkBackedRetrieveEngine
from ragbase.retrieve.types import EngineType

# 旧测试/导入路径继续可用
MemoryRetrieveEngine = ChunkBackedRetrieveEngine


def build_memory_engine(session=None) -> ChunkBackedRetrieveEngine:
    return ChunkBackedRetrieveEngine(session=session, engine_type=EngineType.MEMORY)
