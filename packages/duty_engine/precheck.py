"""接入预检：材料可读性、拆条质量、名录挂接、待确认队列。"""

from __future__ import annotations

from collections import Counter
from typing import Any

from sqlalchemy.orm import Session

from common.models import DutyItem, Material
from org.service import OrgService


def run_precheck(session: Session, batch_id: int, scene_code: str) -> dict[str, Any]:
    items = list(session.query(DutyItem).filter_by(batch_id=batch_id).all())
    materials = list(session.query(Material).filter_by(batch_id=batch_id).all())
    org = OrgService(session)

    unknown_depts: list[str] = []
    for item in items:
        ok, _ = org.resolve_department_name(scene_code, item.department_name)
        if not ok and item.department_name:
            unknown_depts.append(item.department_name)

    pending = [i for i in items if i.needs_confirm]
    empty_text = [i for i in items if not (i.duty_text or "").strip()]
    empty_title = [i for i in items if not (i.matter_title or "").strip()]
    unclear_role = [i for i in items if (i.role or "不明") in {"不明", "", "未明确"}]
    role_dist = Counter(i.role or "不明" for i in items)
    dept_dist = Counter(i.department_name for i in items)

    issues: list[dict[str, Any]] = []
    if not items:
        issues.append({"level": "red", "code": "no_items", "message": "批次无职责条目，无法联审"})
    if not materials:
        issues.append({"level": "yellow", "code": "no_materials", "message": "未登记材料文件"})
    if unknown_depts:
        issues.append(
            {
                "level": "yellow",
                "code": "dept_not_in_directory",
                "message": f"部门名不在名录：{len(set(unknown_depts))} 个",
                "samples": sorted(set(unknown_depts))[:10],
            }
        )
    if pending:
        issues.append(
            {
                "level": "yellow",
                "code": "needs_confirm",
                "message": f"拆条待确认 {len(pending)} 条",
                "count": len(pending),
            }
        )
    if empty_text or empty_title:
        issues.append(
            {
                "level": "yellow",
                "code": "empty_fields",
                "message": f"空标题 {len(empty_title)} / 空正文 {len(empty_text)}",
            }
        )
    if len(unclear_role) > max(3, len(items) // 5):
        issues.append(
            {
                "level": "yellow",
                "code": "many_unclear_roles",
                "message": f"角色不明偏多：{len(unclear_role)}/{len(items)}",
            }
        )

    # 是否建议 OCR：看材料后缀与待确认比例
    ocr_hint = False
    for m in materials:
        name = (m.filename or "").lower()
        if name.endswith(".pdf") and pending:
            ocr_hint = True
    if ocr_hint:
        issues.append(
            {
                "level": "yellow",
                "code": "ocr_recommended",
                "message": "PDF 拆条不稳定，建议启用版面/OCR 增强后再审",
            }
        )

    ready = not any(i["level"] == "red" for i in issues) and len(items) > 0
    return {
        "ready": ready,
        "item_count": len(items),
        "material_count": len(materials),
        "pending_confirm": len(pending),
        "unknown_departments": sorted(set(unknown_depts)),
        "role_distribution": dict(role_dist),
        "department_coverage": dict(dept_dist),
        "issues": issues,
        "recommendations": _recommendations(issues, ready),
    }


def _recommendations(issues: list[dict], ready: bool) -> list[str]:
    tips = []
    if not ready:
        tips.append("先补齐材料入库，再发起联审。")
    codes = {i["code"] for i in issues}
    if "dept_not_in_directory" in codes:
        tips.append("先校准组织名录或修正部门写法，减少挂接失败。")
    if "needs_confirm" in codes:
        tips.append("优先处理待确认拆条，避免用脏数据互核。")
    if "ocr_recommended" in codes:
        tips.append("对扫描件/复杂 PDF 启用版面识别后再跑批。")
    if not tips:
        tips.append("预检通过，可进入多策略联审。")
    return tips


def run_material_precheck(session: Session, material_id: int) -> dict[str, Any]:
    """单份材料预检（PRD F-05 新口径）：可读、内容、归属、拆分。"""
    material = session.get(Material, material_id)
    if material is None:
        return {
            "status": "failed",
            "ready": False,
            "issues": [{"level": "red", "code": "material_missing", "message": "材料不存在"}],
        }

    issues: list[dict[str, Any]] = []
    if not material.org_node_id:
        issues.append(
            {
                "level": "red",
                "code": "org_node_required",
                "message": "未选择组织树归属，不能进入联审",
            }
        )
    else:
        from common.models import OrgNode

        node = session.get(OrgNode, material.org_node_id)
        if node is None:
            issues.append(
                {
                    "level": "red",
                    "code": "org_node_missing",
                    "message": "归属节点不存在",
                }
            )
        elif not node.enabled:
            issues.append(
                {
                    "level": "red",
                    "code": "org_node_disabled",
                    "message": "归属节点已停用，请改选",
                }
            )

    if not (material.storage_path or "").strip():
        issues.append(
            {
                "level": "red",
                "code": "unreadable",
                "message": "文件未落盘或无法读取",
            }
        )

    items = list(session.query(DutyItem).filter_by(material_id=material_id).all())
    if not items:
        issues.append(
            {
                "level": "red",
                "code": "no_duty_content",
                "message": "几乎没有可用的职责描述",
            }
        )

    pending = [i for i in items if i.needs_confirm]
    if pending:
        issues.append(
            {
                "level": "yellow",
                "code": "needs_confirm",
                "message": f"拆条待确认 {len(pending)} 条",
                "count": len(pending),
            }
        )

    has_red = any(i["level"] == "red" for i in issues)
    if has_red:
        status = "failed"
    elif pending:
        status = "needs_confirm"
    else:
        status = "passed"

    return {
        "status": status,
        "ready": status == "passed",
        "material_id": material_id,
        "org_node_id": material.org_node_id,
        "org_path": material.org_path,
        "item_count": len(items),
        "pending_confirm": len(pending),
        "issues": issues,
    }
