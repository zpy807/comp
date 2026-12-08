"""对齐 Ragbase 租户存储配额检查（默认 10GB）。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from ragbase.store.db import RagbaseKnowledge

DEFAULT_STORAGE_QUOTA = 10 * 1024 * 1024 * 1024  # 10GB

# 进程内租户配额账本（Scope A 无独立 tenant 表时用）
_TENANT_QUOTA: dict[int, dict] = {}


def get_tenant_quota(tenant_id: int = 1) -> dict:
    row = _TENANT_QUOTA.setdefault(
        tenant_id,
        {"storage_quota": DEFAULT_STORAGE_QUOTA, "storage_used": 0},
    )
    return row


def set_tenant_quota(tenant_id: int, *, storage_quota: int | None = None) -> dict:
    row = get_tenant_quota(tenant_id)
    if storage_quota is not None:
        row["storage_quota"] = int(storage_quota)
    return row


def reset_tenant_quota(tenant_id: int | None = None) -> None:
    """测试用：清空进程内配额账本。"""
    if tenant_id is None:
        _TENANT_QUOTA.clear()
    else:
        _TENANT_QUOTA.pop(tenant_id, None)


def recalc_storage_used(session: Session, tenant_id: int = 1) -> int:
    rows = (
        session.query(RagbaseKnowledge)
        .filter_by(tenant_id=tenant_id)
        .filter(RagbaseKnowledge.deleted_at.is_(None))
        .all()
    )
    used = 0
    for r in rows:
        used += int(getattr(r, "storage_size", 0) or r.file_size or 0)
    get_tenant_quota(tenant_id)["storage_used"] = used
    return used


def ensure_quota(session: Session, tenant_id: int, additional_bytes: int) -> None:
    """创建 KB / 上传前检查；超限拒绝。"""
    used = recalc_storage_used(session, tenant_id)
    quota = get_tenant_quota(tenant_id)["storage_quota"]
    if quota >= 0 and used + max(0, int(additional_bytes)) > quota:
        raise ValueError("storage quota exceeded")


def add_usage(tenant_id: int, nbytes: int) -> None:
    row = get_tenant_quota(tenant_id)
    row["storage_used"] = max(0, int(row.get("storage_used") or 0) + int(nbytes))


def release_usage(tenant_id: int, nbytes: int) -> None:
    add_usage(tenant_id, -abs(int(nbytes)))
