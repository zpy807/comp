"""WeKnora 兼容表（UUID 字符串主键，字段名对齐 Go types）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from common.models import _utcnow


class WekBase(DeclarativeBase):
    pass


class WekKnowledgeBase(WekBase):
    __tablename__ = "wek_knowledge_bases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(256))
    type: Mapped[str] = mapped_column(String(32), default="document")
    description: Mapped[str] = mapped_column(Text, default="")
    tenant_id: Mapped[int] = mapped_column(Integer, default=1)
    creator_id: Mapped[str] = mapped_column(String(64), default="")
    chunking_config: Mapped[Any] = mapped_column(JSON, default=dict)
    is_temporary: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class WekKnowledge(WekBase):
    __tablename__ = "wek_knowledges"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1)
    knowledge_base_id: Mapped[str] = mapped_column(String(36), index=True)
    type: Mapped[str] = mapped_column(String(32), default="file")
    title: Mapped[str] = mapped_column(String(512), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(1024), default="")
    channel: Mapped[str] = mapped_column(String(50), default="web")
    parse_status: Mapped[str] = mapped_column(String(32), default="pending")
    enable_status: Mapped[str] = mapped_column(String(32), default="enabled")
    file_name: Mapped[str] = mapped_column(String(512), default="")
    folder_path: Mapped[str] = mapped_column(String(1024), default="")
    file_type: Mapped[str] = mapped_column(String(64), default="")
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    file_path: Mapped[str] = mapped_column(String(1024), default="")
    metadata_json: Mapped[Any] = mapped_column("metadata", JSON, default=dict)
    custom_metadata: Mapped[Any] = mapped_column(JSON, default=dict)
    error_message: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class WekChunk(WekBase):
    __tablename__ = "wek_chunks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1)
    knowledge_id: Mapped[str] = mapped_column(String(36), index=True)
    knowledge_base_id: Mapped[str] = mapped_column(String(36), index=True)
    content: Mapped[str] = mapped_column(Text, default="")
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
    embedding: Mapped[Any] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class WekChunkRevision(WekBase):
    __tablename__ = "wek_chunk_revisions"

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


class WekTenantAPIKey(WekBase):
    __tablename__ = "wek_tenant_api_keys"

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


class WekPendingAction(WekBase):
    __tablename__ = "wek_pending_actions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    action_type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[Any] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="pending")
    proposed_by: Mapped[str] = mapped_column(String(64), default="")
    confirmed_by: Mapped[str] = mapped_column(String(64), default="")
    result: Mapped[Any] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class WekAuditLog(WekBase):
    __tablename__ = "wek_audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(64), default="")
    action: Mapped[str] = mapped_column(String(128), default="")
    detail: Mapped[Any] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


def make_weknora_session_factory(db_url: str):
    connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
    engine = create_engine(db_url, future=True, connect_args=connect_args)
    WekBase.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
