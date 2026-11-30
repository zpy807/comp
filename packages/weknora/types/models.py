"""字段名/枚举对齐 WeKnora internal/types（JSON 契约 1:1）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import IntEnum
from typing import Any


class ParseStatus:
    PENDING = "pending"
    PROCESSING = "processing"
    FINALIZING = "finalizing"
    COMPLETED = "completed"
    FAILED = "failed"
    DELETING = "deleting"
    CANCELLED = "cancelled"


class MatchType(IntEnum):
    VECTOR = 0
    KEYWORD = 1
    HYBRID = 2


API_KEY_CAPABILITIES = (
    "retrieve",
    "chat",
    "read_agents",
    "ingest",
    "manage_kbs",
    "manage_agents",
    "message_history",
    "manage_models",
    "manage_mcp_services",
    "manage_datasources",
)


@dataclass
class KnowledgeBase:
    id: str
    name: str
    type: str = "document"  # document | faq | wiki
    description: str = ""
    tenant_id: int = 1
    creator_id: str = ""
    chunking_config: dict[str, Any] = field(default_factory=dict)
    is_temporary: bool = False
    knowledge_count: int = 0
    chunk_count: int = 0
    processing_count: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        # 前端知识库卡片/详情用这些字段判断「已初始化 / 可上传」；
        # Python 侧用本地存储，这里给出联调默认值，避免被设置页拦住。
        return {
            "id": self.id,
            "name": self.name,
            "type": self.type,
            "description": self.description,
            "tenant_id": self.tenant_id,
            "creator_id": self.creator_id,
            "chunking_config": self.chunking_config or {
                "chunk_size": 512,
                "chunk_overlap": 64,
            },
            "is_temporary": self.is_temporary,
            "knowledge_count": self.knowledge_count,
            "document_count": self.knowledge_count,
            "chunk_count": self.chunk_count,
            "processing_count": self.processing_count,
            "summary_model_id": "local-summary",
            "embedding_model_id": "local-embedding",
            "vlm_model_id": "",
            "indexing_strategy": {
                "vector_enabled": True,
                "keyword_enabled": True,
                "wiki_enabled": False,
            },
            "storage_backend_id": "local-default",
            "storage_provider_config": {"provider": "local"},
            "vector_store_source": "system_default",
            "vector_store_name": "本地默认",
            "vector_store_engine_type": "memory",
            "vector_store_status": "ready",
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


@dataclass
class Knowledge:
    id: str
    knowledge_base_id: str
    title: str
    type: str = "file"
    parse_status: str = ParseStatus.PENDING
    enable_status: str = "enabled"
    file_name: str = ""
    file_type: str = ""
    file_size: int = 0
    file_path: str = ""
    folder_path: str = ""
    source: str = ""
    channel: str = "web"
    description: str = ""
    error_message: str = ""
    tenant_id: int = 1
    metadata: dict[str, Any] = field(default_factory=dict)
    custom_metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime | None = None
    updated_at: datetime | None = None
    processed_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "knowledge_base_id": self.knowledge_base_id,
            "type": self.type,
            "title": self.title,
            "description": self.description,
            "source": self.source,
            "channel": self.channel,
            "parse_status": self.parse_status,
            "enable_status": self.enable_status,
            "file_name": self.file_name,
            "folder_path": self.folder_path,
            "file_type": self.file_type,
            "file_size": self.file_size,
            "file_path": self.file_path,
            "metadata": self.metadata,
            "custom_metadata": self.custom_metadata,
            "error_message": self.error_message,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "processed_at": self.processed_at.isoformat() if self.processed_at else None,
        }


@dataclass
class Chunk:
    id: str
    knowledge_id: str
    knowledge_base_id: str
    content: str
    chunk_index: int = 0
    content_revision: int = 0
    index_status: str = "ready"
    is_enabled: bool = True
    start_at: int = 0
    end_at: int = 0
    pre_chunk_id: str = ""
    next_chunk_id: str = ""
    chunk_type: str = "text"
    parent_chunk_id: str = ""
    last_editor_id: str = ""
    source_content: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    tenant_id: int = 1
    embedding: list[float] = field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None

    def embedding_content(self) -> str:
        return (self.content or "").strip()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "knowledge_id": self.knowledge_id,
            "knowledge_base_id": self.knowledge_base_id,
            "content": self.content,
            "content_revision": self.content_revision,
            "index_status": self.index_status,
            "chunk_index": self.chunk_index,
            "is_enabled": self.is_enabled,
            "start_at": self.start_at,
            "end_at": self.end_at,
            "pre_chunk_id": self.pre_chunk_id,
            "next_chunk_id": self.next_chunk_id,
            "chunk_type": self.chunk_type,
            "parent_chunk_id": self.parent_chunk_id,
            "last_editor_id": self.last_editor_id,
            "metadata": self.metadata,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


@dataclass
class ChunkRevision:
    id: str
    chunk_id: str
    revision: int
    content: str
    knowledge_id: str = ""
    knowledge_base_id: str = ""
    is_enabled: bool = True
    editor_id: str = ""
    edit_source: str = "user"
    tenant_id: int = 1
    edited_at: datetime | None = None
    created_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "chunk_id": self.chunk_id,
            "revision": self.revision,
            "content": self.content,
            "knowledge_id": self.knowledge_id,
            "knowledge_base_id": self.knowledge_base_id,
            "is_enabled": self.is_enabled,
            "editor_id": self.editor_id,
            "edit_source": self.edit_source,
            "edited_at": self.edited_at.isoformat() if self.edited_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


@dataclass
class TenantAPIKey:
    id: int
    name: str
    api_key: str
    scope_type: str = "tenant"
    tenant_id: int | None = 1
    full_access: bool = False
    knowledge_base_ids: list[str] = field(default_factory=list)
    capabilities: list[str] = field(default_factory=list)
    revoked_at: datetime | None = None
    created_at: datetime | None = None

    def to_dict(self, *, reveal: bool = False) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "scope_type": self.scope_type,
            "tenant_id": self.tenant_id,
            "full_access": self.full_access,
            "knowledge_base_ids": self.knowledge_base_ids,
            "capabilities": self.capabilities,
            "api_key": self.api_key if reveal else (self.api_key[:8] + "…"),
            "revoked_at": self.revoked_at.isoformat() if self.revoked_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


@dataclass
class SearchParams:
    query_text: str = ""
    query_embedding: list[float] | None = None
    vector_threshold: float = 0.0
    keyword_threshold: float = 0.0
    match_count: int = 5
    disable_keywords_match: bool = False
    disable_vector_match: bool = False
    knowledge_ids: list[str] = field(default_factory=list)
    tag_ids: list[str] = field(default_factory=list)
    knowledge_base_ids: list[str] = field(default_factory=list)
    rerank: dict[str, Any] | None = None


@dataclass
class SearchResult:
    id: str
    content: str
    knowledge_id: str
    knowledge_base_id: str
    score: float
    match_type: int
    chunk_index: int = 0
    knowledge_title: str = ""
    knowledge_filename: str = ""
    knowledge_source: str = ""
    knowledge_channel: str = "web"
    start_at: int = 0
    end_at: int = 0
    seq: int = 0
    chunk_type: str = "text"
    parent_chunk_id: str = ""
    metadata: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "content": self.content,
            "knowledge_id": self.knowledge_id,
            "knowledge_base_id": self.knowledge_base_id,
            "score": self.score,
            "match_type": int(self.match_type),
            "chunk_index": self.chunk_index,
            "knowledge_title": self.knowledge_title,
            "knowledge_filename": self.knowledge_filename,
            "knowledge_source": self.knowledge_source,
            "knowledge_channel": self.knowledge_channel,
            "start_at": self.start_at,
            "end_at": self.end_at,
            "seq": self.seq,
            "chunk_type": self.chunk_type,
            "parent_chunk_id": self.parent_chunk_id,
            "metadata": self.metadata,
            "sub_chunk_id": [],
        }
