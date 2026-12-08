"""Ragbase 兼容表（UUID 字符串主键，字段名对齐 Go types）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from common.models import _utcnow


class RagbaseBase(DeclarativeBase):
    pass


class RagbaseKnowledgeBase(RagbaseBase):
    __tablename__ = "ragbase_knowledge_bases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(256))
    type: Mapped[str] = mapped_column(String(32), default="document")
    description: Mapped[str] = mapped_column(Text, default="")
    tenant_id: Mapped[int] = mapped_column(Integer, default=1)
    creator_id: Mapped[str] = mapped_column(String(64), default="")
    chunking_config: Mapped[Any] = mapped_column(JSON, default=dict)
    image_processing_config: Mapped[Any] = mapped_column(JSON, default=dict)
    indexing_strategy: Mapped[Any] = mapped_column(JSON, default=dict)
    vlm_config: Mapped[Any] = mapped_column(JSON, default=dict)
    asr_config: Mapped[Any] = mapped_column(JSON, default=dict)
    question_generation_config: Mapped[Any] = mapped_column(JSON, default=dict)
    extract_config: Mapped[Any] = mapped_column(JSON, default=dict)
    faq_config: Mapped[Any] = mapped_column(JSON, default=dict)
    wiki_config: Mapped[Any] = mapped_column(JSON, default=dict)
    auto_tag_config: Mapped[Any] = mapped_column(JSON, default=dict)
    profile_config: Mapped[Any] = mapped_column(JSON, default=dict)
    generated_profile: Mapped[Any] = mapped_column(JSON, default=dict)
    summary_model_id: Mapped[str] = mapped_column(String(64), default="local-summary")
    embedding_model_id: Mapped[str] = mapped_column(String(64), default="local-embedding")
    vlm_model_id: Mapped[str] = mapped_column(String(64), default="")
    vector_store_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    storage_backend_id: Mapped[str] = mapped_column(String(64), default="local-default")
    storage_provider_config: Mapped[Any] = mapped_column(JSON, default=dict)
    is_temporary: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class RagbaseKnowledge(RagbaseBase):
    __tablename__ = "ragbase_knowledges"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1)
    knowledge_base_id: Mapped[str] = mapped_column(String(36), index=True)
    type: Mapped[str] = mapped_column(String(32), default="file")
    title: Mapped[str] = mapped_column(String(512), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(1024), default="")
    channel: Mapped[str] = mapped_column(String(50), default="web")
    parse_status: Mapped[str] = mapped_column(String(32), default="pending")
    summary_status: Mapped[str] = mapped_column(String(32), default="none")
    enable_status: Mapped[str] = mapped_column(String(32), default="enabled")
    file_name: Mapped[str] = mapped_column(String(512), default="")
    folder_path: Mapped[str] = mapped_column(String(1024), default="")
    file_type: Mapped[str] = mapped_column(String(64), default="")
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    file_hash: Mapped[str] = mapped_column(String(128), default="")
    file_path: Mapped[str] = mapped_column(String(1024), default="")
    storage_size: Mapped[int] = mapped_column(Integer, default=0)
    metadata_json: Mapped[Any] = mapped_column("metadata", JSON, default=dict)
    custom_metadata: Mapped[Any] = mapped_column(JSON, default=dict)
    last_faq_import_result: Mapped[Any] = mapped_column(JSON, default=dict)
    profile: Mapped[Any] = mapped_column(JSON, default=dict)
    error_message: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class RagbaseChunk(RagbaseBase):
    __tablename__ = "ragbase_chunks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1)
    knowledge_id: Mapped[str] = mapped_column(String(36), index=True)
    knowledge_base_id: Mapped[str] = mapped_column(String(36), index=True)
    content: Mapped[str] = mapped_column(Text, default="")
    context_header: Mapped[str] = mapped_column(Text, default="")
    source_content: Mapped[str] = mapped_column(Text, default="")
    content_revision: Mapped[int] = mapped_column(Integer, default=0)
    index_status: Mapped[str] = mapped_column(String(16), default="ready")
    last_editor_id: Mapped[str] = mapped_column(String(64), default="")
    chunk_index: Mapped[int] = mapped_column(Integer, default=0)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    start_at: Mapped[int] = mapped_column(Integer, default=0)
    end_at: Mapped[int] = mapped_column(Integer, default=0)
    pre_chunk_id: Mapped[str] = mapped_column(String(36), default="")
    next_chunk_id: Mapped[str] = mapped_column(String(36), default="")
    chunk_type: Mapped[str] = mapped_column(String(20), default="text")
    parent_chunk_id: Mapped[str] = mapped_column(String(36), default="")
    metadata_json: Mapped[Any] = mapped_column("metadata", JSON, default=dict)
    source_locators: Mapped[Any] = mapped_column(JSON, default=list)
    embedding: Mapped[Any] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class RagbaseChunkRevision(RagbaseBase):
    __tablename__ = "ragbase_chunk_revisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1)
    knowledge_base_id: Mapped[str] = mapped_column(String(36), default="")
    knowledge_id: Mapped[str] = mapped_column(String(36), default="")
    chunk_id: Mapped[str] = mapped_column(String(36), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text, default="")
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    editor_id: Mapped[str] = mapped_column(String(64), default="")
    edit_source: Mapped[str] = mapped_column(String(16), default="user")
    edited_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseTenantAPIKey(RagbaseBase):
    __tablename__ = "ragbase_tenant_api_keys"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=1)
    scope_type: Mapped[str] = mapped_column(String(16), default="tenant")
    name: Mapped[str] = mapped_column(String(128))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    api_key: Mapped[str] = mapped_column(Text, default="")
    full_access: Mapped[bool] = mapped_column(Boolean, default=False)
    knowledge_base_ids: Mapped[Any] = mapped_column(JSON, default=list)
    capabilities: Mapped[Any] = mapped_column(JSON, default=list)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbasePendingAction(RagbaseBase):
    __tablename__ = "ragbase_pending_actions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    action_type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[Any] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="pending")
    proposed_by: Mapped[str] = mapped_column(String(64), default="")
    confirmed_by: Mapped[str] = mapped_column(String(64), default="")
    result: Mapped[Any] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class RagbaseAuditLog(RagbaseBase):
    """对齐 Go types.AuditLog；保留 actor/detail 以兼容旧写入路径。"""

    __tablename__ = "ragbase_audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=0, index=True)
    # 旧字段：部分调用仍写 actor；新路径优先 actor_user_id
    actor: Mapped[str] = mapped_column(String(64), default="")
    actor_user_id: Mapped[str] = mapped_column(String(36), default="")
    actor_role: Mapped[str] = mapped_column(String(32), default="")
    action: Mapped[str] = mapped_column(String(128), default="")
    scope_type: Mapped[str] = mapped_column(String(32), default="")
    scope_id: Mapped[str] = mapped_column(String(64), default="")
    target_type: Mapped[str] = mapped_column(String(64), default="")
    target_id: Mapped[str] = mapped_column(String(64), default="")
    target_user_id: Mapped[str] = mapped_column(String(36), default="")
    request_path: Mapped[str] = mapped_column(String(512), default="")
    request_method: Mapped[str] = mapped_column(String(16), default="")
    outcome: Mapped[str] = mapped_column(String(32), default="success")
    # detail 即 Go 的 details JSON；API 序列化时同时暴露 details
    detail: Mapped[Any] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseKnowledgeTag(RagbaseBase):
    __tablename__ = "ragbase_knowledge_tags"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    seq_id: Mapped[int] = mapped_column(Integer, default=0, index=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1)
    knowledge_base_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    color: Mapped[str] = mapped_column(String(32), default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseKnowledgeTagRelation(RagbaseBase):
    __tablename__ = "ragbase_knowledge_tag_relations"

    knowledge_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tag_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseKnowledgeSpan(RagbaseBase):
    __tablename__ = "ragbase_knowledge_spans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    knowledge_id: Mapped[str] = mapped_column(String(36), index=True)
    knowledge_base_id: Mapped[str] = mapped_column(String(36), default="")
    attempt_id: Mapped[str] = mapped_column(String(36), default="")
    stage: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(32), default="running")
    message: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    meta: Mapped[Any] = mapped_column(JSON, default=dict)


class RagbaseAsyncTask(RagbaseBase):
    __tablename__ = "ragbase_async_tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    task_type: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(32), default="pending")
    progress: Mapped[int] = mapped_column(Integer, default=0)
    payload: Mapped[Any] = mapped_column(JSON, default=dict)
    result: Mapped[Any] = mapped_column(JSON, default=dict)
    error_message: Mapped[str] = mapped_column(Text, default="")
    # Lite 模式队列名：default / parse / wiki 等，缺省时由 task_type 推断
    queue: Mapped[str] = mapped_column(String(64), default="default")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class RagbaseTaskDeadLetter(RagbaseBase):
    """失败任务死信（对齐 asynq archived / 本地落库）。"""

    __tablename__ = "ragbase_task_dead_letters"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scope: Mapped[str] = mapped_column(String(64), default="")
    scope_id: Mapped[str] = mapped_column(String(64), default="")
    task_type: Mapped[str] = mapped_column(String(64), default="")
    last_error: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[Any] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseVectorStore(RagbaseBase):
    """租户自建向量存储实例（绑定到知识库的 vector_store_id）。"""

    __tablename__ = "ragbase_vector_stores"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1, index=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    engine_type: Mapped[str] = mapped_column(String(50), default="memory")
    connection_config: Mapped[Any] = mapped_column(JSON, default=dict)
    index_config: Mapped[Any] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="ready")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class RagbaseModel(RagbaseBase):
    """对齐 Ragbase models 表：对话/向量/重排/视觉/语音模型配置。"""

    __tablename__ = "ragbase_models"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1, index=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    display_name: Mapped[str] = mapped_column(String(255), default="")
    type: Mapped[str] = mapped_column(String(32), default="KnowledgeQA", index=True)
    source: Mapped[str] = mapped_column(String(32), default="remote")
    description: Mapped[str] = mapped_column(Text, default="")
    parameters: Mapped[Any] = mapped_column(JSON, default=dict)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    is_builtin: Mapped[bool] = mapped_column(Boolean, default=False)
    managed_by: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(32), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class RagbaseModelCatalogConfig(RagbaseBase):
    """系统管理台模型目录覆盖（单例 id=1）。"""

    __tablename__ = "ragbase_model_catalog_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)  # 固定为 1
    version: Mapped[int] = mapped_column(Integer, default=0)
    overlay: Mapped[Any] = mapped_column(JSON, default=dict)
    history: Mapped[Any] = mapped_column(JSON, default=list)
    updated_by: Mapped[str] = mapped_column(String(128), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseAgent(RagbaseBase):
    """自定义智能体（供删除护栏扫描配置里的模型绑定）。"""

    __tablename__ = "ragbase_agents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1, index=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    avatar: Mapped[str] = mapped_column(String(64), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    config: Mapped[Any] = mapped_column(JSON, default=dict)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseTenantKV(RagbaseBase):
    """租户级 KV：空间默认模型、长期记忆配置等（重启不丢）。"""

    __tablename__ = "ragbase_tenant_kv"

    tenant_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseSession(RagbaseBase):
    """对话会话（对齐 Go Session）。"""

    __tablename__ = "ragbase_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1, index=True)
    user_id: Mapped[str] = mapped_column(String(64), default="")
    title: Mapped[str] = mapped_column(String(256), default="新对话")
    description: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[str] = mapped_column(String(32), default="")  # '' | assistant
    source: Mapped[str] = mapped_column(String(32), default="web")  # web|api|im|embed
    project_dir: Mapped[str] = mapped_column(String(1024), default="")
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    parent_session_id: Mapped[str] = mapped_column(String(36), default="")
    fork_message_id: Mapped[str] = mapped_column(String(36), default="")
    is_fork: Mapped[bool] = mapped_column(Boolean, default=False)
    agent_id: Mapped[str] = mapped_column(String(36), default="")
    reasoning_effort: Mapped[str] = mapped_column(String(32), default="")
    meta: Mapped[Any] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class RagbaseMessage(RagbaseBase):
    """会话消息。"""

    __tablename__ = "ragbase_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(36), index=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1)
    role: Mapped[str] = mapped_column(String(32), default="user")
    content: Mapped[str] = mapped_column(Text, default="")
    request_id: Mapped[str] = mapped_column(String(64), default="")
    is_completed: Mapped[bool] = mapped_column(Boolean, default=True)
    run_state: Mapped[str] = mapped_column(String(32), default="")
    mentioned_items: Mapped[Any] = mapped_column(JSON, default=list)
    knowledge_references: Mapped[Any] = mapped_column(JSON, default=list)
    agent_steps: Mapped[Any] = mapped_column(JSON, default=list)
    attachment_ids: Mapped[Any] = mapped_column(JSON, default=list)
    meta: Mapped[Any] = mapped_column(JSON, default=dict)
    rendered_content: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseTemporaryDocument(RagbaseBase):
    """会话临时附件（不进知识库索引）。"""

    __tablename__ = "ragbase_temporary_documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1, index=True)
    session_id: Mapped[str] = mapped_column(String(36), index=True)
    file_name: Mapped[str] = mapped_column(String(512), default="")
    file_type: Mapped[str] = mapped_column(String(64), default="")
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    mime_type: Mapped[str] = mapped_column(String(128), default="")
    storage_path: Mapped[str] = mapped_column(String(1024), default="")
    status: Mapped[str] = mapped_column(String(32), default="uploaded")
    token_count: Mapped[int] = mapped_column(Integer, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    content_text: Mapped[str] = mapped_column(Text, default="")
    image_refs: Mapped[Any] = mapped_column(JSON, default=list)
    error_message: Mapped[str] = mapped_column(Text, default="")
    agent_id: Mapped[str] = mapped_column(String(36), default="")
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseSessionSteer(RagbaseBase):
    """运行中追加消息队列。"""

    __tablename__ = "ragbase_session_steers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(36), index=True)
    assistant_message_id: Mapped[str] = mapped_column(String(36), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    delivery: Mapped[str] = mapped_column(String(16), default="after")  # inject|after
    mentioned_items: Mapped[Any] = mapped_column(JSON, default=list)
    consumed: Mapped[bool] = mapped_column(Boolean, default=False)
    dropped: Mapped[bool] = mapped_column(Boolean, default=False)
    user_message_id: Mapped[str] = mapped_column(String(36), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseSessionArtifact(RagbaseBase):
    """智能体生成的会话产物。"""

    __tablename__ = "ragbase_session_artifacts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(36), index=True)
    message_id: Mapped[str] = mapped_column(String(36), index=True)
    index: Mapped[int] = mapped_column(Integer, default=0)
    handle: Mapped[str] = mapped_column(String(128), default="")
    file_name: Mapped[str] = mapped_column(String(512), default="")
    file_type: Mapped[str] = mapped_column(String(64), default="")
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    source_path: Mapped[str] = mapped_column(String(1024), default="")
    storage_path: Mapped[str] = mapped_column(String(1024), default="")
    version_count: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class RagbaseChatHistoryIndex(RagbaseBase):
    """跨会话消息检索索引（关键词；可选向量字段）。"""

    __tablename__ = "ragbase_chat_history_index"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1, index=True)
    session_id: Mapped[str] = mapped_column(String(36), index=True)
    request_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    session_title: Mapped[str] = mapped_column(String(256), default="")
    query_content: Mapped[str] = mapped_column(Text, default="")
    answer_content: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseMemorySubject(RagbaseBase):
    """记忆身份空间（对齐 Go memory_subjects）。"""

    __tablename__ = "ragbase_memory_subjects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1, index=True)
    subject_id: Mapped[str] = mapped_column(String(512), default="", index=True)
    principal_type: Mapped[str] = mapped_column(String(32), default="web_user")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    block_text: Mapped[str] = mapped_column(Text, default="")
    item_count: Mapped[int] = mapped_column(Integer, default=0)
    write_generation: Mapped[int] = mapped_column(Integer, default=0)
    pending_sessions: Mapped[Any] = mapped_column(JSON, default=list)
    meta: Mapped[Any] = mapped_column(JSON, default=dict)
    last_extracted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    extract_cursor: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    consolidated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    forced_consolidated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseMemoryItem(RagbaseBase):
    """跨会话长期记忆条目。"""

    __tablename__ = "ragbase_memory_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1, index=True)
    user_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    subject_uuid: Mapped[str] = mapped_column(String(36), default="", index=True)
    kind: Mapped[str] = mapped_column(String(32), default="fact")
    content: Mapped[str] = mapped_column(Text, default="")
    topic: Mapped[str] = mapped_column(String(255), default="")
    normalized_key: Mapped[str] = mapped_column(String(255), default="")
    importance: Mapped[int] = mapped_column(Integer, default=3)
    origin: Mapped[str] = mapped_column(String(32), default="manual")
    status: Mapped[str] = mapped_column(String(32), default="active")
    source_session_id: Mapped[str] = mapped_column(String(36), default="")
    source_message_id: Mapped[str] = mapped_column(String(36), default="")
    replaces_id: Mapped[str] = mapped_column(String(36), default="")
    superseded_by: Mapped[str] = mapped_column(String(36), default="")
    use_count: Mapped[int] = mapped_column(Integer, default=0)
    meta: Mapped[Any] = mapped_column(JSON, default=dict)
    valid_from: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    invalid_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class RagbaseMemoryTopicStat(RagbaseBase):
    """主题跟踪（提升为 interest 前）。"""

    __tablename__ = "ragbase_memory_topic_stats"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1, index=True)
    subject_uuid: Mapped[str] = mapped_column(String(36), default="", index=True)
    topic: Mapped[str] = mapped_column(String(255), default="")
    aliases: Mapped[Any] = mapped_column(JSON, default=list)
    hits: Mapped[int] = mapped_column(Integer, default=0)
    threshold: Mapped[int] = mapped_column(Integer, default=3)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseMemoryDocAffinity(RagbaseBase):
    """文档偏好（反复引用的文档）。"""

    __tablename__ = "ragbase_memory_doc_affinities"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1, index=True)
    subject_uuid: Mapped[str] = mapped_column(String(36), default="", index=True)
    knowledge_id: Mapped[str] = mapped_column(String(36), default="")
    knowledge_base_id: Mapped[str] = mapped_column(String(36), default="")
    title: Mapped[str] = mapped_column(String(512), default="")
    hits: Mapped[int] = mapped_column(Integer, default=0)
    last_used_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseMemoryTombstone(RagbaseBase):
    """拒绝/抑制记录，减少重复提取。"""

    __tablename__ = "ragbase_memory_tombstones"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1, index=True)
    subject_uuid: Mapped[str] = mapped_column(String(36), default="", index=True)
    kind: Mapped[str] = mapped_column(String(32), default="item")  # item|topic
    key: Mapped[str] = mapped_column(String(512), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseAutomation(RagbaseBase):
    """定时自动化任务（对齐 Go types.Automation）。"""

    __tablename__ = "ragbase_automations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1, index=True)
    owner_user_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    model_id: Mapped[str] = mapped_column(String(64), default="")
    instruction: Mapped[str] = mapped_column(Text, default="")
    trigger_config: Mapped[Any] = mapped_column(JSON, default=dict)
    session_mode: Mapped[str] = mapped_column(String(16), default="per_run")
    persistent_session_id: Mapped[str] = mapped_column(String(36), default="")
    carry_last_result: Mapped[bool] = mapped_column(Boolean, default=False)
    misfire_policy: Mapped[str] = mapped_column(String(16), default="skip")
    overlap_policy: Mapped[str] = mapped_column(String(16), default="skip")
    access_level: Mapped[str] = mapped_column(String(16), default="confirm")
    approval_timeout_minutes: Mapped[int] = mapped_column(Integer, default=1440)
    limits: Mapped[Any] = mapped_column(JSON, default=dict)
    notify_on_success: Mapped[bool] = mapped_column(Boolean, default=False)
    next_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    last_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_success_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_run_status: Mapped[str] = mapped_column(String(32), default="")
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    paused_reason: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class RagbaseAutomationRun(RagbaseBase):
    """一次自动化执行记录。"""

    __tablename__ = "ragbase_automation_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    automation_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    trigger_kind: Mapped[str] = mapped_column(String(16), default="schedule")
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    session_id: Mapped[str] = mapped_column(String(36), default="")
    user_message_id: Mapped[str] = mapped_column(String(36), default="")
    assistant_message_id: Mapped[str] = mapped_column(String(36), default="")
    owner_instance: Mapped[str] = mapped_column(String(36), default="")
    lease_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    pending_prompt_id: Mapped[str] = mapped_column(String(36), default="")
    resume: Mapped[bool] = mapped_column(Boolean, default=False)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    execution_duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    answer: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    usage: Mapped[Any] = mapped_column(JSON, default=dict)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseNotification(RagbaseBase):
    """站内通知（自动化结果/审批等）。"""

    __tablename__ = "ragbase_notifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1, index=True)
    user_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    kind: Mapped[str] = mapped_column(String(64), default="")
    title: Mapped[str] = mapped_column(String(255), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str] = mapped_column(String(512), default="")
    source_type: Mapped[str] = mapped_column(String(64), default="")
    source_id: Mapped[str] = mapped_column(String(64), default="")
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseAutomationGrant(RagbaseBase):
    """自动化长期授权（从历史审批提升）。"""

    __tablename__ = "ragbase_automation_grants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1, index=True)
    automation_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    owner_user_id: Mapped[str] = mapped_column(String(64), default="")
    grant_key: Mapped[str] = mapped_column(String(255), default="")
    label: Mapped[str] = mapped_column(String(255), default="")
    risk: Mapped[str] = mapped_column(String(32), default="")
    prompt_id: Mapped[str] = mapped_column(String(36), default="")
    tool: Mapped[str] = mapped_column(String(128), default="")
    lapse: Mapped[str] = mapped_column(String(255), default="")
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseAutomationPrompt(RagbaseBase):
    """自动化运行中的审批请求。"""

    __tablename__ = "ragbase_automation_prompts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1)
    automation_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    run_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    tool: Mapped[str] = mapped_column(String(128), default="")
    grant_key: Mapped[str] = mapped_column(String(255), default="")
    label: Mapped[str] = mapped_column(String(255), default="")
    risk: Mapped[str] = mapped_column(String(32), default="write")
    status: Mapped[str] = mapped_column(String(32), default="pending")  # pending|approved|rejected|failed|expired
    detail: Mapped[Any] = mapped_column(JSON, default=dict)
    asked_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    answered_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class RagbaseWikiPage(RagbaseBase):
    """Wiki 页面（对齐 Go WikiPage）。"""

    __tablename__ = "ragbase_wiki_pages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1, index=True)
    knowledge_base_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    slug: Mapped[str] = mapped_column(String(255), default="", index=True)
    title: Mapped[str] = mapped_column(String(512), default="", index=True)
    page_type: Mapped[str] = mapped_column(String(32), default="entity", index=True)
    status: Mapped[str] = mapped_column(String(32), default="published")
    content: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    aliases: Mapped[Any] = mapped_column(JSON, default=list)
    folder_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    category_path: Mapped[Any] = mapped_column(JSON, default=list)
    wiki_path: Mapped[str] = mapped_column(String(1024), default="", index=True)
    depth: Mapped[int] = mapped_column(Integer, default=0)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    source_refs: Mapped[Any] = mapped_column(JSON, default=list)
    chunk_refs: Mapped[Any] = mapped_column(JSON, default=list)
    in_links: Mapped[Any] = mapped_column(JSON, default=list)
    out_links: Mapped[Any] = mapped_column(JSON, default=list)
    page_metadata: Mapped[Any] = mapped_column(JSON, default=dict)
    version: Mapped[int] = mapped_column(Integer, default=1)
    last_edit_source: Mapped[str] = mapped_column(String(16), default="")
    last_editor_id: Mapped[str] = mapped_column(String(64), default="")
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseWikiFolder(RagbaseBase):
    """Wiki 目录节点。"""

    __tablename__ = "ragbase_wiki_folders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1, index=True)
    knowledge_base_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    parent_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    path: Mapped[str] = mapped_column(String(1024), default="")
    depth: Mapped[int] = mapped_column(Integer, default=0)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseWikiPageRevision(RagbaseBase):
    """Wiki 页面历史版本快照。"""

    __tablename__ = "ragbase_wiki_page_revisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1, index=True)
    knowledge_base_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    page_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    slug: Mapped[str] = mapped_column(String(255), default="", index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    title: Mapped[str] = mapped_column(String(512), default="")
    page_type: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(32), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    aliases: Mapped[Any] = mapped_column(JSON, default=list)
    edit_source: Mapped[str] = mapped_column(String(16), default="")
    editor_id: Mapped[str] = mapped_column(String(64), default="")
    edited_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseWikiIssue(RagbaseBase):
    """Wiki 问题标记（对齐 Go WikiPageIssue，兼容旧 summary/detail）。"""

    __tablename__ = "ragbase_wiki_issues"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1, index=True)
    knowledge_base_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    slug: Mapped[str] = mapped_column(String(255), default="", index=True)
    issue_type: Mapped[str] = mapped_column(String(50), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    suspected_knowledge_ids: Mapped[Any] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    reported_by: Mapped[str] = mapped_column(String(100), default="")
    # 旧字段：读时 summary→description，open→pending
    page_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    summary: Mapped[str] = mapped_column(String(512), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseWikiPendingOp(RagbaseBase):
    """Wiki 入库待办（wiki:ingest / wiki:finalize）。"""

    __tablename__ = "ragbase_wiki_pending_ops"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    knowledge_base_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    knowledge_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    task_type: Mapped[str] = mapped_column(String(64), default="wiki:ingest", index=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    fail_count: Mapped[int] = mapped_column(Integer, default=0)
    payload: Mapped[Any] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseGraphEntity(RagbaseBase):
    """知识图谱实体。"""

    __tablename__ = "ragbase_graph_entities"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    knowledge_base_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    name: Mapped[str] = mapped_column(String(512), default="", index=True)
    entity_type: Mapped[str] = mapped_column(String(128), default="")
    properties: Mapped[Any] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseGraphRelation(RagbaseBase):
    """知识图谱关系。"""

    __tablename__ = "ragbase_graph_relations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    knowledge_base_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    from_entity_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    to_entity_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    relation_type: Mapped[str] = mapped_column(String(128), default="")
    properties: Mapped[Any] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RagbaseOrganization(RagbaseBase):
    """对照 organizations：跨租户协作组织。"""

    __tablename__ = "ragbase_organizations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    owner_id: Mapped[str] = mapped_column(String(36), default="")
    owner_tenant_id: Mapped[int] = mapped_column(Integer, default=0)
    invite_code: Mapped[str] = mapped_column(String(32), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class RagbaseOrgTenantMember(RagbaseBase):
    """对照 organization_tenant_members：租户在组织里的成员角色。"""

    __tablename__ = "ragbase_org_tenant_members"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    tenant_id: Mapped[int] = mapped_column(Integer, index=True)
    role: Mapped[str] = mapped_column(String(32), default="viewer")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class RagbaseKBShare(RagbaseBase):
    """对照 kb_shares：知识库共享到组织。"""

    __tablename__ = "ragbase_kb_shares"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    knowledge_base_id: Mapped[str] = mapped_column(String(36), index=True)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    shared_by_user_id: Mapped[str] = mapped_column(String(36), default="")
    source_tenant_id: Mapped[int] = mapped_column(Integer, default=0, index=True)
    permission: Mapped[str] = mapped_column(String(32), default="viewer")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


def make_ragbase_session_factory(db_url: str):
    connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
    engine = create_engine(db_url, future=True, connect_args=connect_args)
    RagbaseBase.metadata.create_all(engine)
    _sqlite_add_missing_columns(engine, db_url)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


_KB_EXTRA_COLS = {
    "indexing_strategy": "JSON DEFAULT '{}'",
    "vlm_config": "JSON DEFAULT '{}'",
    "asr_config": "JSON DEFAULT '{}'",
    "question_generation_config": "JSON DEFAULT '{}'",
    "extract_config": "JSON DEFAULT '{}'",
    "faq_config": "JSON DEFAULT '{}'",
    "wiki_config": "JSON DEFAULT '{}'",
    "auto_tag_config": "JSON DEFAULT '{}'",
    "profile_config": "JSON DEFAULT '{}'",
    "generated_profile": "JSON DEFAULT '{}'",
    "summary_model_id": "VARCHAR(64) DEFAULT 'local-summary'",
    "embedding_model_id": "VARCHAR(64) DEFAULT 'local-embedding'",
    "vlm_model_id": "VARCHAR(64) DEFAULT ''",
    "vector_store_id": "VARCHAR(64)",
    "storage_backend_id": "VARCHAR(64) DEFAULT 'local-default'",
    "storage_provider_config": "JSON DEFAULT '{}'",
    "image_processing_config": "JSON DEFAULT '{}'",
}

_KN_EXTRA_COLS = {
    "summary_status": "VARCHAR(32) DEFAULT 'none'",
    "file_hash": "VARCHAR(128) DEFAULT ''",
    "storage_size": "INTEGER DEFAULT 0",
    "last_faq_import_result": "JSON DEFAULT '{}'",
    "profile": "JSON DEFAULT '{}'",
}

_MEMORY_ITEM_EXTRA_COLS = {
    "subject_uuid": "VARCHAR(36) DEFAULT ''",
    "normalized_key": "VARCHAR(255) DEFAULT ''",
    "replaces_id": "VARCHAR(36) DEFAULT ''",
    "superseded_by": "VARCHAR(36) DEFAULT ''",
    "valid_from": "DATETIME",
    "invalid_at": "DATETIME",
    "expires_at": "DATETIME",
}

_AUDIT_EXTRA_COLS = {
    "tenant_id": "INTEGER DEFAULT 0",
    "actor_user_id": "VARCHAR(36) DEFAULT ''",
    "actor_role": "VARCHAR(32) DEFAULT ''",
    "outcome": "VARCHAR(32) DEFAULT 'success'",
    "scope_type": "VARCHAR(32) DEFAULT ''",
    "scope_id": "VARCHAR(64) DEFAULT ''",
    "target_type": "VARCHAR(64) DEFAULT ''",
    "target_id": "VARCHAR(64) DEFAULT ''",
    "target_user_id": "VARCHAR(36) DEFAULT ''",
    "request_path": "VARCHAR(512) DEFAULT ''",
    "request_method": "VARCHAR(16) DEFAULT ''",
}

_ASYNC_TASK_EXTRA_COLS = {
    "queue": "VARCHAR(64) DEFAULT 'default'",
}

_AGENT_EXTRA_COLS = {
    "description": "TEXT DEFAULT ''",
    "avatar": "VARCHAR(64) DEFAULT ''",
    "created_by": "VARCHAR(64) DEFAULT ''",
}

_WIKI_PAGE_EXTRA_COLS = {
    "tenant_id": "INTEGER DEFAULT 1",
    "slug": "VARCHAR(255) DEFAULT ''",
    "page_type": "VARCHAR(32) DEFAULT 'entity'",
    "status": "VARCHAR(32) DEFAULT 'published'",
    "summary": "TEXT DEFAULT ''",
    "aliases": "JSON DEFAULT '[]'",
    "folder_id": "VARCHAR(36) DEFAULT ''",
    "category_path": "JSON DEFAULT '[]'",
    "wiki_path": "VARCHAR(1024) DEFAULT ''",
    "depth": "INTEGER DEFAULT 0",
    "sort_order": "INTEGER DEFAULT 0",
    "source_refs": "JSON DEFAULT '[]'",
    "chunk_refs": "JSON DEFAULT '[]'",
    "in_links": "JSON DEFAULT '[]'",
    "out_links": "JSON DEFAULT '[]'",
    "page_metadata": "JSON DEFAULT '{}'",
    "version": "INTEGER DEFAULT 1",
    "last_edit_source": "VARCHAR(16) DEFAULT ''",
    "last_editor_id": "VARCHAR(64) DEFAULT ''",
    "deleted_at": "DATETIME",
}

_WIKI_ISSUE_EXTRA_COLS = {
    "tenant_id": "INTEGER DEFAULT 1",
    "slug": "VARCHAR(255) DEFAULT ''",
    "issue_type": "VARCHAR(50) DEFAULT ''",
    "description": "TEXT DEFAULT ''",
    "suspected_knowledge_ids": "JSON DEFAULT '[]'",
    "reported_by": "VARCHAR(100) DEFAULT ''",
    "deleted_at": "DATETIME",
}

_MODEL_EXTRA_COLS = {
    "display_name": "VARCHAR(255) DEFAULT ''",
    "description": "TEXT DEFAULT ''",
    "is_builtin": "BOOLEAN DEFAULT 0",
    "managed_by": "VARCHAR(32) DEFAULT ''",
    "status": "VARCHAR(32) DEFAULT 'active'",
    "deleted_at": "DATETIME",
}


def _sqlite_add_missing_columns(engine, db_url: str) -> None:
    if not db_url.startswith("sqlite"):
        return
    with engine.begin() as conn:
        def _ensure(table: str, needed: dict[str, str]) -> None:
            rows = conn.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()
            if not rows:
                return
            cols = {r[1] for r in rows}
            for name, decl in needed.items():
                if name not in cols:
                    conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")

        chunk_rows = conn.exec_driver_sql("PRAGMA table_info(ragbase_chunks)").fetchall()
        chunk_cols = {r[1] for r in chunk_rows} if chunk_rows else set()
        if chunk_rows and "source_locators" not in chunk_cols:
            conn.exec_driver_sql(
                "ALTER TABLE ragbase_chunks ADD COLUMN source_locators JSON DEFAULT '[]'"
            )
        _ensure(
            "ragbase_chunks",
            {
                "context_header": "TEXT DEFAULT ''",
                "source_locators": "JSON DEFAULT '[]'",
            },
        )
        _ensure("ragbase_knowledge_bases", _KB_EXTRA_COLS)
        _ensure("ragbase_knowledges", _KN_EXTRA_COLS)
        _ensure("ragbase_audit_logs", _AUDIT_EXTRA_COLS)
        _ensure("ragbase_async_tasks", _ASYNC_TASK_EXTRA_COLS)
        _ensure("ragbase_agents", _AGENT_EXTRA_COLS)
        _ensure("ragbase_models", _MODEL_EXTRA_COLS)
        _ensure("ragbase_wiki_pages", _WIKI_PAGE_EXTRA_COLS)
        _ensure("ragbase_wiki_issues", _WIKI_ISSUE_EXTRA_COLS)
        _ensure("ragbase_memory_items", _MEMORY_ITEM_EXTRA_COLS)
        _ensure(
            "ragbase_messages",
            {
                "rendered_content": "TEXT DEFAULT ''",
            },
        )
