"""CompositeRetrieveEngine：按 RetrieverType 路由，写操作广播。"""

from __future__ import annotations

from typing import Any

from weknora.retrieve.types import RetrieveParams, RetrieveResult, RetrieverEngineParams


class _EngineInfo:
    def __init__(self, engine: Any, retriever_types: list[str]):
        self.engine = engine
        self.retriever_types = list(retriever_types)


class CompositeRetrieveEngine:
    def __init__(self, engine_infos: list[_EngineInfo] | None = None):
        self._engine_infos = list(engine_infos or [])

    @classmethod
    def from_registry(
        cls, registry: Any, engine_params: list[RetrieverEngineParams]
    ) -> CompositeRetrieveEngine:
        by_type: dict[str, _EngineInfo] = {}
        for ep in engine_params:
            svc = registry.GetRetrieveEngineService(ep.engine_type)
            support = svc.Support()
            if ep.retriever_type not in support:
                raise ValueError(
                    f"retrieval engine {svc.EngineType()} does not support "
                    f"retriever type: {ep.retriever_type}"
                )
            et = svc.EngineType()
            if et in by_type:
                by_type[et].retriever_types.append(ep.retriever_type)
            else:
                by_type[et] = _EngineInfo(svc, [ep.retriever_type])
        return cls(list(by_type.values()))

    @classmethod
    def from_single_service(cls, svc: Any) -> CompositeRetrieveEngine:
        return cls([_EngineInfo(svc, list(svc.Support()))])

    def SupportRetriever(self, retriever_type: str) -> bool:
        return any(retriever_type in ei.retriever_types for ei in self._engine_infos)

    def engines(self) -> list[Any]:
        return [ei.engine for ei in self._engine_infos]

    def set_session(self, session) -> None:
        for ei in self._engine_infos:
            if hasattr(ei.engine, "set_session"):
                ei.engine.set_session(session)

    def Retrieve(self, retrieve_params: list[RetrieveParams]) -> list[RetrieveResult]:
        # 串行执行：进程内引擎共用同一个 SQLAlchemy Session（尤其 SQLite）不能跨线程。
        results: list[RetrieveResult] = []
        errors: list[Exception] = []

        def _one(param: RetrieveParams) -> list[RetrieveResult]:
            for ei in self._engine_infos:
                if param.retriever_type in ei.retriever_types:
                    return ei.engine.Retrieve(param)
            raise ValueError(f"retriever type {param.retriever_type} not found")

        for p in retrieve_params:
            try:
                results.extend(_one(p))
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        if errors and not results:
            raise errors[0]
        if errors:
            # 部分成功：保留结果并抛出聚合错误的第一项，调用方可降级
            raise errors[0]
        return results

    def BatchUpdateChunkEnabledStatus(self, chunk_status: dict[str, bool]) -> None:
        for ei in self._engine_infos:
            ei.engine.BatchUpdateChunkEnabledStatus(chunk_status)

    def DeleteByChunkIDList(self, chunk_ids: list[str], dimension: int = 0) -> None:
        for ei in self._engine_infos:
            if hasattr(ei.engine, "DeleteByChunkIDList"):
                ei.engine.DeleteByChunkIDList(chunk_ids, dimension)

    def DeleteByKnowledgeIDList(self, knowledge_ids: list[str], dimension: int = 0) -> None:
        for ei in self._engine_infos:
            if hasattr(ei.engine, "DeleteByKnowledgeIDList"):
                ei.engine.DeleteByKnowledgeIDList(knowledge_ids, dimension)

    def DeleteByKnowledgeBaseID(self, knowledge_base_id: str, dimension: int = 0) -> None:
        for ei in self._engine_infos:
            if hasattr(ei.engine, "DeleteByKnowledgeBaseID"):
                ei.engine.DeleteByKnowledgeBaseID(knowledge_base_id, dimension)

    def BatchSave(self, index_infos: list[dict], params: dict | None = None) -> None:
        for ei in self._engine_infos:
            if hasattr(ei.engine, "BatchSave"):
                ei.engine.BatchSave(index_infos, params)

    def EstimateStorageSize(self, index_infos: list[dict]) -> int:
        total = 0
        for ei in self._engine_infos:
            total += ei.engine.EstimateStorageSize(index_infos)
        return total
