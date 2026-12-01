from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class FindingCategory(str, Enum):
    overlap = "overlap"
    omission = "omission"
    vague = "vague"
    broken_handoff = "broken_handoff"
    suspended = "suspended"
    conflict = "conflict"
    hard_to_assign = "hard_to_assign"


class OrgScene(Base):
    __tablename__ = "org_scenes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(128))
    framework_mounted: Mapped[bool] = mapped_column(Boolean, default=False)
    framework_version: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)

    departments: Mapped[list["Department"]] = relationship(back_populates="scene")
    batches: Mapped[list["AuditBatch"]] = relationship(back_populates="scene")


class Department(Base):
    __tablename__ = "departments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scene_id: Mapped[int] = mapped_column(ForeignKey("org_scenes.id"))
    code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(128))
    dept_type: Mapped[str] = mapped_column(String(64), default="")
    parent_name: Mapped[str] = mapped_column(String(128), default="")
    summary: Mapped[str] = mapped_column(Text, default="")

    scene: Mapped[OrgScene] = relationship(back_populates="departments")


class Material(Base):
    __tablename__ = "materials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scene_id: Mapped[int] = mapped_column(ForeignKey("org_scenes.id"))
    batch_id: Mapped[Optional[int]] = mapped_column(ForeignKey("audit_batches.id"), nullable=True)
    department_name: Mapped[str] = mapped_column(String(128), default="")
    filename: Mapped[str] = mapped_column(String(256))
    material_type: Mapped[str] = mapped_column(String(64), default="duty_list")
    # duty_list | staffing_table（编制表预留，首期不做审核）
    storage_path: Mapped[str] = mapped_column(String(512), default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), default="uploaded")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class MaterialVersion(Base):
    """材料改稿版本快照，用于行级差异对比。"""

    __tablename__ = "material_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("materials.id"))
    version: Mapped[int] = mapped_column(Integer, default=1)
    filename: Mapped[str] = mapped_column(String(256), default="")
    storage_path: Mapped[str] = mapped_column(String(512), default="")
    item_snapshot: Mapped[Any] = mapped_column(JSON, default=list)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class DutyItem(Base):
    __tablename__ = "duty_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scene_id: Mapped[int] = mapped_column(ForeignKey("org_scenes.id"))
    batch_id: Mapped[int] = mapped_column(ForeignKey("audit_batches.id"))
    material_id: Mapped[Optional[int]] = mapped_column(ForeignKey("materials.id"), nullable=True)
    seq: Mapped[str] = mapped_column(String(32), default="")
    department_name: Mapped[str] = mapped_column(String(128))
    office_name: Mapped[str] = mapped_column(String(128), default="")
    matter_title: Mapped[str] = mapped_column(String(256))
    duty_text: Mapped[str] = mapped_column(Text, default="")
    role: Mapped[str] = mapped_column(String(32), default="不明")
    basis: Mapped[str] = mapped_column(String(256), default="")
    remark: Mapped[str] = mapped_column(Text, default="")
    source_ref: Mapped[str] = mapped_column(String(256), default="")
    needs_confirm: Mapped[bool] = mapped_column(Boolean, default=False)


class AuditBatch(Base):
    __tablename__ = "audit_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scene_id: Mapped[int] = mapped_column(ForeignKey("org_scenes.id"))
    name: Mapped[str] = mapped_column(String(128))
    # draft → ingested → reviewed_machine → in_review → finalized
    status: Mapped[str] = mapped_column(String(32), default="draft")
    framework_mounted: Mapped[bool] = mapped_column(Boolean, default=False)
    framework_version: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    rule_pack_version: Mapped[str] = mapped_column(String(64), default="v1")
    model_version: Mapped[str] = mapped_column(String(64), default="")
    precheck_report: Mapped[Any] = mapped_column(JSON, default=dict)
    pipeline_trace: Mapped[Any] = mapped_column(JSON, default=list)
    assignee: Mapped[str] = mapped_column(String(64), default="")
    return_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)

    scene: Mapped[OrgScene] = relationship(back_populates="batches")
    findings: Mapped[list["Finding"]] = relationship(back_populates="batch")


class Finding(Base):
    __tablename__ = "findings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("audit_batches.id"))
    finding_key: Mapped[str] = mapped_column(String(64))
    category: Mapped[str] = mapped_column(String(32))
    matter: Mapped[str] = mapped_column(String(256), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    departments: Mapped[Any] = mapped_column(JSON, default=list)
    evidence: Mapped[Any] = mapped_column(JSON, default=list)
    strategy: Mapped[str] = mapped_column(String(64), default="structural_rules")
    confidence: Mapped[str] = mapped_column(String(16), default="high")
    conflict_type: Mapped[str] = mapped_column(String(64), default="")
    cluster_key: Mapped[str] = mapped_column(String(128), default="")
    llm_suggestion: Mapped[str] = mapped_column(Text, default="")
    # 企业级审核字段
    severity: Mapped[str] = mapped_column(String(16), default="yellow")
    # red | yellow | green
    review_hint: Mapped[str] = mapped_column(Text, default="")
    strategy_trace: Mapped[Any] = mapped_column(JSON, default=list)
    channels: Mapped[Any] = mapped_column(JSON, default=list)
    # 命中通道：structural / graph / semantic / llm / framework / kb
    needs_human: Mapped[bool] = mapped_column(Boolean, default=True)
    human_status: Mapped[str] = mapped_column(String(32), default="pending")
    human_note: Mapped[str] = mapped_column(Text, default="")

    batch: Mapped[AuditBatch] = relationship(back_populates="findings")


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    actor: Mapped[str] = mapped_column(String(64), default="system")
    action: Mapped[str] = mapped_column(String(128))
    detail: Mapped[Any] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


def make_session_factory(db_url: str = "sqlite:///./data/duty_platform.db"):
    # 确保知识底座/权限表一并建表
    from common import platform_models  # noqa: F401

    connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
    engine = create_engine(db_url, future=True, connect_args=connect_args)
    Base.metadata.create_all(engine)
    if db_url.startswith("sqlite"):
        with engine.begin() as conn:
            _ensure_sqlite_column(
                conn, "index_jobs", "stage", "VARCHAR(32) DEFAULT 'queued'"
            )
            _ensure_sqlite_column(conn, "findings", "conflict_type", "VARCHAR(64) DEFAULT ''")
            _ensure_sqlite_column(conn, "findings", "cluster_key", "VARCHAR(128) DEFAULT ''")
            _ensure_sqlite_column(conn, "findings", "llm_suggestion", "TEXT DEFAULT ''")
            _ensure_sqlite_column(conn, "findings", "severity", "VARCHAR(16) DEFAULT 'yellow'")
            _ensure_sqlite_column(conn, "findings", "review_hint", "TEXT DEFAULT ''")
            _ensure_sqlite_column(conn, "findings", "strategy_trace", "JSON")
            _ensure_sqlite_column(conn, "findings", "channels", "JSON")
            _ensure_sqlite_column(conn, "findings", "needs_human", "BOOLEAN DEFAULT 1")
            _ensure_sqlite_column(conn, "audit_batches", "model_version", "VARCHAR(64) DEFAULT ''")
            _ensure_sqlite_column(conn, "audit_batches", "precheck_report", "JSON")
            _ensure_sqlite_column(conn, "audit_batches", "pipeline_trace", "JSON")
            _ensure_sqlite_column(conn, "audit_batches", "assignee", "VARCHAR(64) DEFAULT ''")
            _ensure_sqlite_column(conn, "audit_batches", "return_note", "TEXT DEFAULT ''")
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def _ensure_sqlite_column(conn, table: str, column: str, ddl_type: str) -> None:
    from sqlalchemy import text

    cols = {r[1] for r in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()}
    if cols and column not in cols:
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type}"))
