"""模型类型与删除护栏结构，对齐 Ragbase internal/types/model.go。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

MODEL_TYPES = ("KnowledgeQA", "Embedding", "Rerank", "VLLM", "ASR")
MODEL_STATUSES = ("active", "downloading", "download_failed")
MODEL_SOURCES = (
    "local",
    "remote",
    "aliyun",
    "zhipu",
    "volcengine",
    "deepseek",
    "hunyuan",
    "minimax",
    "openai",
    "gemini",
    "mimo",
    "siliconflow",
    "jina",
    "openrouter",
    "litellm",
    "requesty",
    "nvidia",
    "novita",
    "azure_openai",
)

MODEL_ID_MAX_LEN = 64
MODEL_DISPLAY_NAME_MAX_LEN = 255
MODEL_USAGE_LIST_LIMIT = 50

# 空间默认模型槽位 → 允许的模型类型
DEFAULT_SLOT_TYPES: dict[str, tuple[str, ...]] = {
    "chat_model_id": ("KnowledgeQA",),
    "utility_model_id": ("KnowledgeQA",),
    "embedding_model_id": ("Embedding",),
    "rerank_model_id": ("Rerank",),
    "vlm_model_id": ("VLLM", "KnowledgeQA"),
    "asr_model_id": ("ASR",),
}


@dataclass
class ModelUsageResource:
    id: str
    name: str
    bindings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "bindings": list(self.bindings)}


@dataclass
class ModelUsageMemory:
    bindings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"bindings": list(self.bindings)}


@dataclass
class ModelUsageDetails:
    knowledge_bases: list[ModelUsageResource] = field(default_factory=list)
    agents: list[ModelUsageResource] = field(default_factory=list)
    long_term_memory: ModelUsageMemory = field(default_factory=ModelUsageMemory)
    knowledge_base_total: int = 0
    agent_total: int = 0

    def in_use(self) -> bool:
        return (
            self.knowledge_base_total > 0
            or self.agent_total > 0
            or bool(self.knowledge_bases)
            or bool(self.agents)
            or bool(self.long_term_memory.bindings)
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "knowledge_bases": [x.to_dict() for x in self.knowledge_bases],
            "agents": [x.to_dict() for x in self.agents],
            "long_term_memory": self.long_term_memory.to_dict(),
            "knowledge_base_total": self.knowledge_base_total,
            "agent_total": self.agent_total,
        }


class ModelInUseError(ValueError):
    """删除时仍有知识库/智能体引用该模型。"""

    def __init__(self, message: str, usage: ModelUsageDetails):
        super().__init__(message)
        self.usage = usage
