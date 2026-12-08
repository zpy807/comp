"""检索引擎类型与参数，对齐 Ragbase internal/types/retriever.go + retrieval_config.go。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class EngineType:
    POSTGRES = "postgres"
    SQLITE = "sqlite"
    MEMORY = "memory"
    ELASTICSEARCH_V7 = "elasticsearch_v7"
    ELASTICSEARCH_V8 = "elasticsearch_v8"
    OPENSEARCH = "opensearch"
    QDRANT = "qdrant"
    MILVUS = "milvus"
    WEAVIATE = "weaviate"
    DORIS = "doris"
    TENCENT_VECTORDB = "tencent_vectordb"


class RetrieverType:
    VECTOR = "vector"
    KEYWORDS = "keywords"


# RETRIEVE_DRIVER 别名：memory → 基于分块表的本地引擎（测试/兼容）
# sqlite 保持独立适配器（ragbase_lite_embeddings）；产品默认是 postgres
_DRIVER_ALIASES: dict[str, str] = {
    # 历史写法仍可用；实现走 chunk_backed
}


def normalize_engine_type(raw: str) -> str:
    t = (raw or "").strip().lower()
    return _DRIVER_ALIASES.get(t, t)


@dataclass
class RetrieveParams:
    query: str = ""
    embedding: list[float] = field(default_factory=list)
    knowledge_base_ids: list[str] = field(default_factory=list)
    knowledge_ids: list[str] = field(default_factory=list)
    tag_ids: list[str] = field(default_factory=list)
    exclude_knowledge_ids: list[str] = field(default_factory=list)
    exclude_chunk_ids: list[str] = field(default_factory=list)
    top_k: int = 50
    threshold: float = 0.0
    knowledge_type: str = ""
    retriever_type: str = RetrieverType.VECTOR
    additional_params: dict[str, Any] = field(default_factory=dict)
    # 图片向量：知识库是否允许召回 image_*（由上层按 KB 配置写入）
    image_vector_enabled_by_kb: dict[str, bool] = field(default_factory=dict)


@dataclass
class IndexWithScore:
    id: str = ""
    content: str = ""
    source_id: str = ""
    chunk_id: str = ""
    knowledge_id: str = ""
    knowledge_base_id: str = ""
    tag_id: str = ""
    score: float = 0.0
    vector_score: float = 0.0
    match_type: int = 0  # MatchType.VECTOR / KEYWORD / HYBRID
    is_enabled: bool = True
    chunk_type: str = "text"
    chunk_index: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class RetrieveResult:
    results: list[IndexWithScore] = field(default_factory=list)
    engine_type: str = ""
    retriever_type: str = ""
    error: Exception | None = None


@dataclass
class RetrieverEngineParams:
    engine_type: str
    retriever_type: str


@dataclass
class RetrievalConfig:
    """租户检索配置；RRF 默认值对齐 Go GetEffective*。"""

    embedding_top_k: int = 50
    vector_threshold: float = 0.15
    keyword_threshold: float = 0.3
    rerank_top_k: int = 10
    rerank_threshold: float = 0.2
    rerank_model_id: str = ""
    rrf_k: int = 0
    rrf_vector_weight: float = 0.0
    rrf_keyword_weight: float = 0.0

    def GetEffectiveRRFK(self) -> int:
        if self.rrf_k <= 0:
            return 60
        return self.rrf_k

    def GetEffectiveRRFWeights(self) -> tuple[float, float]:
        # 中文专名/机构名场景关键词更稳；默认略提高关键词权重，避免向量噪声盖住命中
        if self.rrf_vector_weight == 0 and self.rrf_keyword_weight == 0:
            return 0.55, 0.45
        vw = self.rrf_vector_weight if self.rrf_vector_weight > 0 else 0.55
        kw = self.rrf_keyword_weight if self.rrf_keyword_weight > 0 else 0.45
        return vw, kw

    # 白话别名
    def get_effective_rrf_k(self) -> int:
        return self.GetEffectiveRRFK()

    def get_effective_rrf_weights(self) -> tuple[float, float]:
        return self.GetEffectiveRRFWeights()

    def to_dict(self) -> dict[str, Any]:
        return {
            "embedding_top_k": self.embedding_top_k,
            "vector_threshold": self.vector_threshold,
            "keyword_threshold": self.keyword_threshold,
            "rerank_top_k": self.rerank_top_k,
            "rerank_threshold": self.rerank_threshold,
            "rerank_model_id": self.rerank_model_id,
            "rrf_k": self.GetEffectiveRRFK(),
            "rrf_vector_weight": self.GetEffectiveRRFWeights()[0],
            "rrf_keyword_weight": self.GetEffectiveRRFWeights()[1],
            # 兼容文档字段名
            "vector_weight": self.GetEffectiveRRFWeights()[0],
            "keyword_weight": self.GetEffectiveRRFWeights()[1],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> RetrievalConfig:
        data = data or {}
        return cls(
            embedding_top_k=int(data.get("embedding_top_k") or 50),
            vector_threshold=float(data.get("vector_threshold") or 0.15),
            keyword_threshold=float(data.get("keyword_threshold") or 0.3),
            rerank_top_k=int(data.get("rerank_top_k") or 10),
            rerank_threshold=float(data.get("rerank_threshold") or 0.2),
            rerank_model_id=str(data.get("rerank_model_id") or ""),
            rrf_k=int(data.get("rrf_k") or 0),
            rrf_vector_weight=float(
                data.get("rrf_vector_weight") or data.get("vector_weight") or 0
            ),
            rrf_keyword_weight=float(
                data.get("rrf_keyword_weight") or data.get("keyword_weight") or 0
            ),
        )


# 各驱动默认支持的检索类型（对齐 Go retrieverEngineMapping）
ENGINE_SUPPORT: dict[str, list[str]] = {
    EngineType.MEMORY: [RetrieverType.KEYWORDS, RetrieverType.VECTOR],
    EngineType.SQLITE: [RetrieverType.KEYWORDS, RetrieverType.VECTOR],
    EngineType.POSTGRES: [RetrieverType.KEYWORDS, RetrieverType.VECTOR],
    EngineType.ELASTICSEARCH_V7: [RetrieverType.KEYWORDS],
    EngineType.ELASTICSEARCH_V8: [RetrieverType.KEYWORDS, RetrieverType.VECTOR],
    EngineType.OPENSEARCH: [RetrieverType.KEYWORDS, RetrieverType.VECTOR],
    EngineType.QDRANT: [RetrieverType.KEYWORDS, RetrieverType.VECTOR],
    EngineType.MILVUS: [RetrieverType.VECTOR, RetrieverType.KEYWORDS],
    EngineType.WEAVIATE: [RetrieverType.KEYWORDS, RetrieverType.VECTOR],
    EngineType.DORIS: [RetrieverType.KEYWORDS, RetrieverType.VECTOR],
    EngineType.TENCENT_VECTORDB: [RetrieverType.KEYWORDS, RetrieverType.VECTOR],
}


def default_engine_params_for_driver(driver: str) -> list[RetrieverEngineParams]:
    et = normalize_engine_type(driver)
    support = ENGINE_SUPPORT.get(et) or ENGINE_SUPPORT.get(driver) or []
    # 注册键与 EngineType() 返回值一致
    engine_key = et or driver
    return [RetrieverEngineParams(engine_type=engine_key, retriever_type=rt) for rt in support]
