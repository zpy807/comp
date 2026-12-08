"""KVHybridRetrieveEngine：把 Repository 包装成 RetrieveEngineService。"""

from __future__ import annotations

from typing import Any

from ragbase.retrieve.types import RetrieveParams, RetrieveResult


class KVHybridRetrieveEngine:
    """对齐 keywords_vector_hybrid_indexer.go 的薄包装。"""

    def __init__(self, repository: Any, engine_type: str):
        self._repo = repository
        self._engine_type = engine_type

    def EngineType(self) -> str:
        return self._engine_type

    def Support(self) -> list[str]:
        return list(self._repo.Support())

    def Retrieve(self, params: RetrieveParams) -> list[RetrieveResult]:
        return self._repo.Retrieve(params)

    def Save(self, index_info: dict[str, Any], params: dict[str, Any] | None = None) -> None:
        self._repo.Save(index_info, params)

    def BatchSave(
        self, index_infos: list[dict[str, Any]], params: dict[str, Any] | None = None
    ) -> None:
        self._repo.BatchSave(index_infos, params)

    def DeleteByChunkIDList(self, chunk_ids: list[str], dimension: int = 0) -> None:
        self._repo.DeleteByChunkIDList(chunk_ids, dimension)

    def DeleteByKnowledgeIDList(self, knowledge_ids: list[str], dimension: int = 0) -> None:
        self._repo.DeleteByKnowledgeIDList(knowledge_ids, dimension)

    def DeleteByKnowledgeBaseID(self, knowledge_base_id: str, dimension: int = 0) -> None:
        self._repo.DeleteByKnowledgeBaseID(knowledge_base_id, dimension)

    def BatchUpdateChunkEnabledStatus(self, chunk_status: dict[str, bool]) -> None:
        self._repo.BatchUpdateChunkEnabledStatus(chunk_status)

    def EstimateStorageSize(self, index_infos: list[dict[str, Any]]) -> int:
        return self._repo.EstimateStorageSize(index_infos)

    def BatchUpdateChunkTagID(self, chunk_tag_ids: dict[str, str]) -> None:
        if hasattr(self._repo, "BatchUpdateChunkTagID"):
            self._repo.BatchUpdateChunkTagID(chunk_tag_ids)

    def CopyIndices(
        self,
        source_ids: list[str],
        target_ids: list[str],
        dimension: int = 0,
    ) -> None:
        if hasattr(self._repo, "CopyIndices"):
            self._repo.CopyIndices(source_ids, target_ids, dimension)

    def set_session(self, session) -> None:
        if hasattr(self._repo, "set_session"):
            self._repo.set_session(session)
