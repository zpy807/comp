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
    storage_path: Mapped[str] = mapped_column(String(512), default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), default="uploaded")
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
    status: Mapped[str] = mapped_column(String(32), default="open")
    framework_mounted: Mapped[bool] = mapped_column(Boolean, default=False)
    framework_version: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    rule_pack_version: Mapped[str] = mapped_column(String(64), default="v1")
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
    from sqlalchemy import text

    connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
    engine = create_engine(db_url, future=True, connect_args=connect_args)
    Base.metadata.create_all(engine)
    if db_url.startswith("sqlite"):
        with engine.begin() as conn:
            cols = {
                r[1]
                for r in conn.execute(text("PRAGMA table_info(index_jobs)")).fetchall()
            }
            if cols and "stage" not in cols:
                conn.execute(
                    text(
                        "ALTER TABLE index_jobs ADD COLUMN stage VARCHAR(32) DEFAULT 'queued'"
                    )
                )
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
