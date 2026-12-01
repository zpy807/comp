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
        from weknora.services.knowledge_base import KnowledgeBaseService

        return KnowledgeBaseService
    if name == "KnowledgeService":
        from weknora.services.knowledge import KnowledgeService

        return KnowledgeService
    if name == "ChunkService":
        from weknora.services.chunk import ChunkService

        return ChunkService
    if name == "HybridSearchService":
        from weknora.services.retriever import HybridSearchService

        return HybridSearchService
    if name == "TenantAPIKeyService":
        from weknora.services.api_key import TenantAPIKeyService

        return TenantAPIKeyService
    if name == "AgentService":
        from weknora.services.agent import AgentService

        return AgentService
    if name == "ModelService":
        from weknora.services.model import ModelService

        return ModelService
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
