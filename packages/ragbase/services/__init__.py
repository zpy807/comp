"""服务层导出；延迟加载以避免 retrieve ↔ services 循环导入。"""

from __future__ import annotations

__all__ = [
    "KnowledgeBaseService",
    "KnowledgeService",
    "ChunkService",
    "HybridSearchService",
    "TenantAPIKeyService",
    "AgentService",
    "ModelService",
]


def __getattr__(name: str):
    if name == "KnowledgeBaseService":
        from ragbase.services.knowledge_base import KnowledgeBaseService

        return KnowledgeBaseService
    if name == "KnowledgeService":
        from ragbase.services.knowledge import KnowledgeService

        return KnowledgeService
    if name == "ChunkService":
        from ragbase.services.chunk import ChunkService

        return ChunkService
    if name == "HybridSearchService":
        from ragbase.services.retriever import HybridSearchService

        return HybridSearchService
    if name == "TenantAPIKeyService":
        from ragbase.services.api_key import TenantAPIKeyService

        return TenantAPIKeyService
    if name == "AgentService":
        from ragbase.services.agent import AgentService

        return AgentService
    if name == "ModelService":
        from ragbase.services.model import ModelService

        return ModelService
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
