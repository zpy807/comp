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
    # 旧字段：P0 并行保留；新产品口径不再使用「挂载对照框架」
    framework_mounted: Mapped[bool] = mapped_column(Boolean, default=False)
    framework_version: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)

    departments: Mapped[list["Department"]] = relationship(back_populates="scene")
    batches: Mapped[list["AuditBatch"]] = relationship(back_populates="scene")
    org_nodes: Mapped[list["OrgNode"]] = relationship(back_populates="scene")
    review_rules: Mapped[list["ReviewRule"]] = relationship(back_populates="scene")
    audit_reviews: Mapped[list["AuditReview"]] = relationship(back_populates="scene")


class Department(Base):
    """旧扁平名录表。P0 保留供旧 ingest/pipeline 使用；新路径用 OrgNode。"""

    __tablename__ = "departments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scene_id: Mapped[int] = mapped_column(ForeignKey("org_scenes.id"))
    code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(128))
    dept_type: Mapped[str] = mapped_column(String(64), default="")
    parent_name: Mapped[str] = mapped_column(String(128), default="")
    summary: Mapped[str] = mapped_column(Text, default="")

    scene: Mapped[OrgScene] = relationship(back_populates="departments")


class OrgNode(Base):
    """组织树节点（设计 §2.2）。"""

    __tablename__ = "org_nodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scene_id: Mapped[int] = mapped_column(ForeignKey("org_scenes.id"))
    parent_id: Mapped[Optional[int]] = mapped_column(ForeignKey("org_nodes.id"), nullable=True)
    code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(128))
    level_type: Mapped[str] = mapped_column(String(64), default="department")
    aliases: Mapped[Any] = mapped_column(JSON, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    path_cache: Mapped[str] = mapped_column(String(512), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)

    scene: Mapped[OrgScene] = relationship(back_populates="org_nodes")
    parent: Mapped[Optional["OrgNode"]] = relationship(
        "OrgNode",
        remote_side="OrgNode.id",
        foreign_keys=[parent_id],
        back_populates="children",
    )
    children: Mapped[list["OrgNode"]] = relationship(
        "OrgNode",
        foreign_keys=[parent_id],
        back_populates="parent",
    )


class RuleCheckType(Base):
    """内置分类标签表（兼容旧库）。产品侧已取消「问题类型」配置页，分类以 BUILTIN_CHECK_TYPE_CODES / 联审提示词为准。"""

    __tablename__ = "rule_check_types"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    label: Mapped[str] = mapped_column(String(128))
    hint: Mapped[str] = mapped_column(String(256), default="")
    # 保留列兼容旧库；产品侧已废弃，风险等级改由大模型逐条判定
    severity_default: Mapped[str] = mapped_column(String(16), default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=100)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    is_builtin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)


# 联审智能体固定分类（产品不再提供「问题类型」配置页；规则归档也只用这套）
BUILTIN_CHECK_TYPE_CODES: frozenset[str] = frozenset(
    {
        "omission",
        "vague",
        "broken_handoff",
        "conflict",
        "coverage",
        "overlap",
        "hard_to_assign",
        "suspended",
    }
)


def resolve_builtin_check_type(raw: str | None, *, default: str = "vague") -> str:
    """空值回落到默认；未知编码报错。供规则写入与联审展示对齐。"""
    code = (raw or "").strip() or default
    if code not in BUILTIN_CHECK_TYPE_CODES:
        raise ValueError(f"不支持的内置分类：{code}")
    return code


DEFAULT_RULE_CHECK_TYPES: list[dict[str, Any]] = [
    # 遗漏：事项写了，但没点名谁负责
    {"code": "omission", "label": "遗漏", "hint": "未指定责任人", "sort_order": 10},
    # 模糊：写了，但说不清，没法定责
    {"code": "vague", "label": "模糊", "hint": "不明确，无法定责", "sort_order": 20},
    # 流程不完整：上下游对不上，没有端到端
    {
        "code": "broken_handoff",
        "label": "流程不完整",
        "hint": "业务流程不完整，没有端对端",
        "sort_order": 30,
    },
    # 冲突：两边说法打架
    {"code": "conflict", "label": "冲突", "hint": "责任描述冲突", "sort_order": 40},
    # 应管未管：该有人管的事，整条都没人认领（和「遗漏」不同：遗漏是写了没点名，这里是该管的事项缺失主责）
    {
        "code": "coverage",
        "label": "应管未管",
        "hint": "该管的事项没人认领主责",
        "sort_order": 50,
    },
    # 重叠：多个主责
    {"code": "overlap", "label": "重叠", "hint": "同一事项多个主责", "sort_order": 60},
]


def ensure_default_rule_check_types(session) -> int:
    """写入/刷新内置问题类型；停用已废弃的「难定责」。返回新增条数。"""
    added = 0
    by_code = {row.code: row for row in session.query(RuleCheckType).all()}
    for item in DEFAULT_RULE_CHECK_TYPES:
        row = by_code.get(item["code"])
        if row is None:
            session.add(
                RuleCheckType(
                    code=item["code"],
                    label=item["label"],
                    hint=item.get("hint") or "",
                    # 风险等级改由大模型逐条判定，问题类型不再带默认严重度
                    severity_default="",
                    sort_order=int(item.get("sort_order") or 100),
                    enabled=True,
                    is_builtin=True,
                )
            )
            added += 1
            continue
        # 内置默认口径随产品更新；自定义新增类型（非 builtin）不改
        if row.is_builtin:
            row.label = item["label"]
            row.hint = item.get("hint") or ""
            row.severity_default = ""
            row.sort_order = int(item.get("sort_order") or 100)
            row.enabled = True
    # 「难定责」与遗漏/模糊/应管未管重叠，不再作为默认问题类型
    legacy = by_code.get("hard_to_assign")
    if legacy is not None:
        legacy.enabled = False
        legacy.is_builtin = True
        legacy.label = legacy.label or "难定责"
        legacy.hint = "已停用（与遗漏/模糊/应管未管重复）"
    session.flush()
    return added


class ReviewRule(Base):
    """正式审核规则（设计 §2.3）。无归属不得 enabled=true。"""

    __tablename__ = "review_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scene_id: Mapped[int] = mapped_column(ForeignKey("org_scenes.id"))
    rule_key: Mapped[str] = mapped_column(String(128))
    version: Mapped[str] = mapped_column(String(32), default="v1")
    name: Mapped[str] = mapped_column(String(256), default="")
    check_type: Mapped[str] = mapped_column(String(64))
    owner_dept_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("org_nodes.id"), nullable=True
    )
    scope_level: Mapped[str] = mapped_column(String(64), default="*")
    scope_dept_ids: Mapped[Any] = mapped_column(JSON, default=list)
    scope_all_in_level: Mapped[bool] = mapped_column(Boolean, default=False)
    overrides_parent: Mapped[bool] = mapped_column(Boolean, default=True)
    definition: Mapped[Any] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # 来源规范码：manual / knowledge_extract / feedback
    source: Mapped[str] = mapped_column(String(64), default="manual")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)

    scene: Mapped[OrgScene] = relationship(back_populates="review_rules")


class RuleSuggestion(Base):
    """未生效的规则建议（F-16 / 待审草稿）。"""

    __tablename__ = "rule_suggestions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scene_id: Mapped[int] = mapped_column(ForeignKey("org_scenes.id"))
    source: Mapped[str] = mapped_column(String(64), default="manual")
    proposed_rule_key: Mapped[str] = mapped_column(String(128), default="")
    check_type: Mapped[str] = mapped_column(String(64), default="")
    proposed_owner_dept_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    proposed_scope_level: Mapped[str] = mapped_column(String(64), default="")
    proposed_scope_dept_ids: Mapped[Any] = mapped_column(JSON, default=list)
    proposed_scope_all_in_level: Mapped[bool] = mapped_column(Boolean, default=False)
    definition: Mapped[Any] = mapped_column(JSON, default=dict)
    source_refs: Mapped[Any] = mapped_column(JSON, default=list)
    support_stats: Mapped[Any] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="pending")
    reject_reason: Mapped[str] = mapped_column(String(256), default="")
    accepted_rule_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_from_feedback_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_from_knowledge_id: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    decided_by: Mapped[str] = mapped_column(String(64), default="")


class FeedbackEvent(Base):
    """人审经验（F-21 飞轮）。"""

    __tablename__ = "feedback_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scene_id: Mapped[int] = mapped_column(ForeignKey("org_scenes.id"))
    audit_review_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("audit_reviews.id"), nullable=True
    )
    finding_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    rule_suggestion_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    actor: Mapped[str] = mapped_column(String(64), default="system")
    action: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[Any] = mapped_column(JSON, default=dict)
    learnable: Mapped[bool] = mapped_column(Boolean, default=True)
    promotion_status: Mapped[str] = mapped_column(String(32), default="recorded")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class WorkTopic(Base):
    """常见工作主题与缺口（F-22）。"""

    __tablename__ = "work_topics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scene_id: Mapped[int] = mapped_column(ForeignKey("org_scenes.id"))
    title: Mapped[str] = mapped_column(String(256))
    aliases: Mapped[Any] = mapped_column(JSON, default=list)
    linked_rule_ids: Mapped[Any] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(32), default="gap")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class Material(Base):
    __tablename__ = "materials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scene_id: Mapped[int] = mapped_column(ForeignKey("org_scenes.id"))
    # 旧字段：P0 保留
    batch_id: Mapped[Optional[int]] = mapped_column(ForeignKey("audit_batches.id"), nullable=True)
    department_name: Mapped[str] = mapped_column(String(128), default="")
    # 新字段：组织树归属（可空，旧链路不填）
    org_node_id: Mapped[Optional[int]] = mapped_column(ForeignKey("org_nodes.id"), nullable=True)
    org_path: Mapped[str] = mapped_column(String(512), default="")
    level_type: Mapped[str] = mapped_column(String(64), default="")
    content_sha256: Mapped[str] = mapped_column(String(64), default="")
    precheck_report: Mapped[Any] = mapped_column(JSON, default=dict)
    uploaded_by: Mapped[str] = mapped_column(String(64), default="")
    filename: Mapped[str] = mapped_column(String(256))
    material_type: Mapped[str] = mapped_column(String(64), default="duty_list")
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
    # 旧字段：P0 保留；新路径可只填 material_id + org_node_id
    batch_id: Mapped[Optional[int]] = mapped_column(ForeignKey("audit_batches.id"), nullable=True)
    material_id: Mapped[Optional[int]] = mapped_column(ForeignKey("materials.id"), nullable=True)
    org_node_id: Mapped[Optional[int]] = mapped_column(ForeignKey("org_nodes.id"), nullable=True)
    org_path: Mapped[str] = mapped_column(String(512), default="")
    seq: Mapped[str] = mapped_column(String(32), default="")
    department_name: Mapped[str] = mapped_column(String(128), default="")
    office_name: Mapped[str] = mapped_column(String(128), default="")
    matter_title: Mapped[str] = mapped_column(String(256))
    duty_text: Mapped[str] = mapped_column(Text, default="")
    role: Mapped[str] = mapped_column(String(32), default="不明")
    basis: Mapped[str] = mapped_column(String(256), default="")
    remark: Mapped[str] = mapped_column(Text, default="")
    source_ref: Mapped[str] = mapped_column(String(256), default="")
    source_page: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    source_table: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    source_row: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    source_col: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    needs_confirm: Mapped[bool] = mapped_column(Boolean, default=False)
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    ext_fields: Mapped[Any] = mapped_column(JSON, default=dict)


class AuditBatch(Base):
    """旧联审批次表。P0 保留；新路径用 AuditReview。"""

    __tablename__ = "audit_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scene_id: Mapped[int] = mapped_column(ForeignKey("org_scenes.id"))
    name: Mapped[str] = mapped_column(String(128))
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


class AuditReview(Base):
    """新联审对象：勾选材料，不设批次（设计 §2.10）。"""

    __tablename__ = "audit_reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scene_id: Mapped[int] = mapped_column(ForeignKey("org_scenes.id"))
    name: Mapped[str] = mapped_column(String(128), default="")
    status: Mapped[str] = mapped_column(String(32), default="draft")
    material_ids: Mapped[Any] = mapped_column(JSON, default=list)
    rules_used: Mapped[Any] = mapped_column(JSON, default=list)
    coverage_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    model_version: Mapped[str] = mapped_column(String(64), default="off")
    precheck_summary: Mapped[Any] = mapped_column(JSON, default=dict)
    pipeline_trace: Mapped[Any] = mapped_column(JSON, default=list)
    skipped_stages: Mapped[Any] = mapped_column(JSON, default=list)
    assignee: Mapped[str] = mapped_column(String(64), default="")
    return_note: Mapped[str] = mapped_column(Text, default="")
    report_manifest_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    finalized_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)

    scene: Mapped[OrgScene] = relationship(back_populates="audit_reviews")
    findings: Mapped[list["Finding"]] = relationship(back_populates="review")


class Finding(Base):
    __tablename__ = "findings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # 旧字段：P0 保留
    batch_id: Mapped[Optional[int]] = mapped_column(ForeignKey("audit_batches.id"), nullable=True)
    # 新字段
    audit_review_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("audit_reviews.id"), nullable=True
    )
    finding_key: Mapped[str] = mapped_column(String(64))
    category: Mapped[str] = mapped_column(String(32))
    matter: Mapped[str] = mapped_column(String(256), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    departments: Mapped[Any] = mapped_column(JSON, default=list)
    org_node_ids: Mapped[Any] = mapped_column(JSON, default=list)
    evidence: Mapped[Any] = mapped_column(JSON, default=list)
    rule_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    rule_key: Mapped[str] = mapped_column(String(128), default="")
    rule_version: Mapped[str] = mapped_column(String(32), default="")
    rule_scope: Mapped[Any] = mapped_column(JSON, default=dict)
    strategy: Mapped[str] = mapped_column(String(64), default="structural_rules")
    confidence: Mapped[str] = mapped_column(String(16), default="high")
    conflict_type: Mapped[str] = mapped_column(String(64), default="")
    cluster_key: Mapped[str] = mapped_column(String(128), default="")
    llm_suggestion: Mapped[str] = mapped_column(Text, default="")
    severity: Mapped[str] = mapped_column(String(16), default="yellow")
    # 这一条为何定成红/黄/绿（给人看的分档依据）
    severity_reason: Mapped[str] = mapped_column(Text, default="")
    review_hint: Mapped[str] = mapped_column(Text, default="")
    strategy_trace: Mapped[Any] = mapped_column(JSON, default=list)
    channels: Mapped[Any] = mapped_column(JSON, default=list)
    source_kind: Mapped[str] = mapped_column(String(64), default="cross_check")
    needs_human: Mapped[bool] = mapped_column(Boolean, default=True)
    human_status: Mapped[str] = mapped_column(String(32), default="pending")
    human_note: Mapped[str] = mapped_column(Text, default="")
    decision_version: Mapped[int] = mapped_column(Integer, default=0)

    batch: Mapped[Optional[AuditBatch]] = relationship(back_populates="findings")
    review: Mapped[Optional[AuditReview]] = relationship(back_populates="findings")


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    audit_review_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    actor: Mapped[str] = mapped_column(String(64), default="system")
    action: Mapped[str] = mapped_column(String(128))
    detail: Mapped[Any] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


def validate_review_rule_scope(
    *,
    scope_level: str,
    scope_dept_ids: list | None,
    scope_all_in_level: bool,
    enabled: bool,
    owner_dept_id: int | None = None,
    require_owner: bool = True,
) -> None:
    """启用规则前校验归属；无归属不得 enabled。"""
    if not enabled:
        return
    if require_owner and not owner_dept_id:
        raise ValueError("启用规则必须指定归属部门 owner_dept_id")
    level = (scope_level or "").strip()
    if not level:
        raise ValueError("启用规则必须指定适用层级 scope_level")
    depts = list(scope_dept_ids or [])
    if level != "*" and not scope_all_in_level and not depts:
        raise ValueError("启用规则须指定部门列表，或声明该层全部部门")


def validate_rule_definition(definition: dict | None, *, strict: bool = False) -> list[str]:
    """检查规则 definition 结构；返回缺失项列表。strict 时缺必填则抛错。"""
    definition = definition or {}
    missing: list[str] = []
    for key in ("intent", "applies_when", "decide", "evidence_need"):
        val = definition.get(key)
        if val is None or val == "" or val == []:
            missing.append(key)
    has_signals = bool(definition.get("look_for") or definition.get("ask_claims"))
    detectors = definition.get("detectors") or {}
    # 兼容旧字段：仅有 detectors / coverage_matters / vague_patterns 也可过闸
    legacy = bool(
        detectors
        or definition.get("coverage_matters")
        or definition.get("vague_patterns")
        or definition.get("upstream_markers")
    )
    if not has_signals and not legacy:
        missing.append("look_for|ask_claims|detectors")
    if strict and missing:
        raise ValueError("规则判定内容缺少必填项: " + ", ".join(missing))
    return missing


def make_session_factory(db_url: str = "sqlite:///./data/duty_platform.db"):
    # 确保知识底座/权限表一并建表
    from common import platform_models  # noqa: F401

    connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
    engine = create_engine(db_url, future=True, connect_args=connect_args)
    Base.metadata.create_all(engine)
    # 问题类型字典：空库写入默认项
    bootstrap = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    with bootstrap() as seed_session:
        ensure_default_rule_check_types(seed_session)
        seed_session.commit()
    if db_url.startswith("sqlite"):
        with engine.begin() as conn:
            _ensure_sqlite_column(
                conn, "index_jobs", "stage", "VARCHAR(32) DEFAULT 'queued'"
            )
            _ensure_sqlite_column(conn, "findings", "conflict_type", "VARCHAR(64) DEFAULT ''")
            _ensure_sqlite_column(conn, "findings", "cluster_key", "VARCHAR(128) DEFAULT ''")
            _ensure_sqlite_column(conn, "findings", "llm_suggestion", "TEXT DEFAULT ''")
            _ensure_sqlite_column(conn, "findings", "severity", "VARCHAR(16) DEFAULT 'yellow'")
            _ensure_sqlite_column(conn, "findings", "severity_reason", "TEXT DEFAULT ''")
            _ensure_sqlite_column(conn, "findings", "review_hint", "TEXT DEFAULT ''")
            _ensure_sqlite_column(conn, "findings", "strategy_trace", "JSON")
            _ensure_sqlite_column(conn, "findings", "channels", "JSON")
            _ensure_sqlite_column(conn, "findings", "needs_human", "BOOLEAN DEFAULT 1")
            _ensure_sqlite_column(conn, "findings", "audit_review_id", "INTEGER")
            _ensure_sqlite_column(conn, "findings", "org_node_ids", "JSON")
            _ensure_sqlite_column(conn, "findings", "rule_id", "INTEGER")
            _ensure_sqlite_column(conn, "findings", "rule_key", "VARCHAR(128) DEFAULT ''")
            _ensure_sqlite_column(conn, "findings", "rule_version", "VARCHAR(32) DEFAULT ''")
            _ensure_sqlite_column(conn, "findings", "rule_scope", "JSON")
            _ensure_sqlite_column(conn, "findings", "source_kind", "VARCHAR(64) DEFAULT 'cross_check'")
            _ensure_sqlite_column(conn, "findings", "decision_version", "INTEGER DEFAULT 0")
            _ensure_sqlite_column(conn, "audit_batches", "model_version", "VARCHAR(64) DEFAULT ''")
            _ensure_sqlite_column(conn, "audit_batches", "precheck_report", "JSON")
            _ensure_sqlite_column(conn, "audit_batches", "pipeline_trace", "JSON")
            _ensure_sqlite_column(conn, "audit_batches", "assignee", "VARCHAR(64) DEFAULT ''")
            _ensure_sqlite_column(conn, "audit_batches", "return_note", "TEXT DEFAULT ''")
            _ensure_sqlite_column(conn, "materials", "org_node_id", "INTEGER")
            _ensure_sqlite_column(conn, "materials", "org_path", "VARCHAR(512) DEFAULT ''")
            _ensure_sqlite_column(conn, "materials", "level_type", "VARCHAR(64) DEFAULT ''")
            _ensure_sqlite_column(conn, "materials", "content_sha256", "VARCHAR(64) DEFAULT ''")
            _ensure_sqlite_column(conn, "materials", "precheck_report", "JSON")
            _ensure_sqlite_column(conn, "materials", "uploaded_by", "VARCHAR(64) DEFAULT ''")
            _ensure_sqlite_column(conn, "duty_items", "org_node_id", "INTEGER")
            _ensure_sqlite_column(conn, "duty_items", "org_path", "VARCHAR(512) DEFAULT ''")
            _ensure_sqlite_column(conn, "duty_items", "source_page", "INTEGER")
            _ensure_sqlite_column(conn, "duty_items", "source_table", "INTEGER")
            _ensure_sqlite_column(conn, "duty_items", "source_row", "INTEGER")
            _ensure_sqlite_column(conn, "duty_items", "source_col", "INTEGER")
            _ensure_sqlite_column(conn, "duty_items", "content_hash", "VARCHAR(64) DEFAULT ''")
            _ensure_sqlite_column(conn, "duty_items", "ext_fields", "JSON")
            _ensure_sqlite_column(conn, "audit_events", "audit_review_id", "INTEGER")
            _ensure_sqlite_column(conn, "review_rules", "owner_dept_id", "INTEGER")
            _ensure_sqlite_column(conn, "review_rules", "overrides_parent", "BOOLEAN DEFAULT 1")
            _ensure_sqlite_column(conn, "review_rules", "created_by", "VARCHAR(64) DEFAULT ''")
            _ensure_sqlite_column(
                conn, "review_rules", "source", "VARCHAR(64) DEFAULT 'manual'"
            )
            _ensure_sqlite_column(
                conn, "rule_suggestions", "proposed_rule_key", "VARCHAR(128) DEFAULT ''"
            )
            _ensure_sqlite_column(conn, "rule_suggestions", "proposed_owner_dept_id", "INTEGER")
            _ensure_sqlite_column(
                conn, "rule_suggestions", "created_from_knowledge_id", "VARCHAR(128) DEFAULT ''"
            )
            # 旧库 duty_items / findings 的 batch_id 可能是 NOT NULL；组织树入库不再填批次。
            _ensure_sqlite_nullable(conn, "duty_items", "batch_id")
            _ensure_sqlite_nullable(conn, "findings", "batch_id")
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def _ensure_sqlite_column(conn, table: str, column: str, ddl_type: str) -> None:
    from sqlalchemy import text

    cols = {r[1] for r in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()}
    if cols and column not in cols:
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type}"))


def _ensure_sqlite_nullable(conn, table: str, column: str) -> None:
    """SQLite 把某列从 NOT NULL 改成可空（重建表）。"""
    from sqlalchemy import text

    info = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
    if not info:
        return
    target = next((r for r in info if r[1] == column), None)
    # PRAGMA: cid, name, type, notnull, dflt_value, pk
    if target is None or int(target[3] or 0) == 0:
        return

    cols = [str(r[1]) for r in info]
    col_list = ", ".join(f'"{c}"' for c in cols)
    tmp = f"{table}__nullable_{column}"
    conn.execute(text("PRAGMA foreign_keys=OFF"))
    conn.execute(text(f'DROP TABLE IF EXISTS "{tmp}"'))
    # 用现有行结构建新表，再把目标列改成可空
    type_parts = []
    for r in info:
        name, typ, notnull, dflt, pk = r[1], r[2] or "", int(r[3] or 0), r[4], int(r[5] or 0)
        piece = f'"{name}" {typ or "TEXT"}'
        if pk:
            piece += " PRIMARY KEY"
        elif name == column:
            pass  # 故意不加 NOT NULL
        elif notnull:
            piece += " NOT NULL"
        if dflt is not None:
            piece += f" DEFAULT {dflt}"
        type_parts.append(piece)
    conn.execute(text(f'CREATE TABLE "{tmp}" ({", ".join(type_parts)})'))
    conn.execute(text(f'INSERT INTO "{tmp}" ({col_list}) SELECT {col_list} FROM "{table}"'))
    conn.execute(text(f'DROP TABLE "{table}"'))
    conn.execute(text(f'ALTER TABLE "{tmp}" RENAME TO "{table}"'))
    conn.execute(text("PRAGMA foreign_keys=ON"))
