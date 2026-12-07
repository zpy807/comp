# -*- coding: utf-8 -*-
"""权责清单一键冷启动：解析 → 建/对齐组织 → 抽规则草稿（可选按部门写材料，规则入口默认不写）。"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from common.adapters import FileStore
from common.models import DutyItem, Material, MaterialVersion, OrgNode, OrgScene
from duty_engine.power_list_rules import propose_rules_from_power_list
from ingest.duty_parser import DutyParserDispatcher
from org.service import OrgService

_ITEM_FIELDS = (
    "seq",
    "department_name",
    "office_name",
    "matter_title",
    "duty_text",
    "role",
    "basis",
    "remark",
    "source_ref",
    "needs_confirm",
)


def bootstrap_from_power_list(
    session: Session,
    *,
    scene: OrgScene,
    path: Path,
    file_store: FileStore,
    actor: str = "system",
    ingest_items: bool = False,
    extract_rules: bool = True,
    force_create_org: bool = False,
    replace_materials: bool = False,
    infer_org_hierarchy: bool = True,
) -> dict[str, Any]:
    """
    从权责/职责清单冷启动（xlsx / docx / pdf / csv / 目录）。
    - 无组织时建部门节点（挂牌进 aliases；富表科室进处室）
    - 有组织时按主名/别名对齐；可选大模型推断上下级并改挂
    - 默认只抽规则草稿；ingest_items=True 时才按部门写材料（供脚本/联调，规则管理页不用）
    - 可选：生成 coverage/overlap 规则建议
    """
    path = Path(path)
    dispatcher = DutyParserDispatcher()
    parsed = dispatcher.parse_power_list(path)
    # Word/乱版：大模型补抽；整齐 Excel 保持表格路径
    try:
        from duty_engine.power_list_llm_extract import enrich_power_list_parsed

        parsed = enrich_power_list_parsed(parsed, path)
    except Exception as exc:  # 抽取失败不阻断冷启动
        parsed = dict(parsed)
        parsed["llm_extract"] = {"applied": False, "error": str(exc)}
    items = list(parsed.get("items") or [])
    sections = list(parsed.get("org_sections") or [])
    if not sections and items:
        # 无段标题时按条目部门名补段
        seen: set[str] = set()
        for it in items:
            name = (it.get("department_name") or "").strip()
            if name and name not in seen:
                seen.add(name)
                sections.append({"primary": name, "aliases": [], "raw": name, "ordinal": ""})

    # 把条目里的科室补进对应部门段，便于建处室节点
    offices_by_dept: dict[str, list[str]] = {}
    for it in items:
        dept = (it.get("department_name") or "").strip()
        office = (it.get("office_name") or "").strip()
        if not dept or not office:
            continue
        bucket = offices_by_dept.setdefault(dept, [])
        if office not in bucket:
            bucket.append(office)
    for sec in sections:
        primary = (sec.get("primary") or "").strip()
        merged = list(sec.get("offices") or [])
        for o in offices_by_dept.get(primary, []):
            if o not in merged:
                merged.append(o)
        if merged:
            sec["offices"] = merged

    hierarchy_rows = None
    hierarchy_meta: dict[str, Any] = {"applied": False, "requested": bool(infer_org_hierarchy)}
    if infer_org_hierarchy and sections:
        try:
            from duty_engine.power_list_org_hierarchy import infer_org_hierarchy as _infer_org

            dept_names = [
                (sec.get("primary") or "").strip()
                for sec in sections
                if (sec.get("primary") or "").strip()
            ]
            inferred = _infer_org(dept_names, path=path)
            if inferred and inferred.get("rows"):
                hierarchy_rows = list(inferred["rows"])
                hierarchy_meta = {
                    "applied": True,
                    "requested": True,
                    "source": inferred.get("source") or "llm",
                    "row_count": len(hierarchy_rows),
                }
            else:
                hierarchy_meta["reason"] = "empty_or_unavailable"
        except Exception as exc:
            hierarchy_meta["error"] = str(exc)

    org = OrgService(session)
    org_result = org.ensure_org_from_power_sections(
        scene,
        sections,
        force_create=force_create_org,
        hierarchy_rows=hierarchy_rows,
    )
    # 汇总推断摘要（写入失败时 ensure 仍可能扁平成功）
    org_hier = dict(org_result.get("hierarchy") or {})
    org_hier.update(hierarchy_meta)
    if hierarchy_rows is None:
        org_hier["applied"] = False
    org_result["hierarchy"] = org_hier
    dept_node_ids: dict[str, int] = dict(org_result.get("dept_node_ids") or {})

    # 条目部门名 → 节点（含别名回写主名）
    id_to_node = {
        n.id: n
        for n in session.query(OrgNode).filter_by(scene_id=scene.id, enabled=True).all()
    }
    for it in items:
        raw_dept = (it.get("department_name") or "").strip()
        nid = dept_node_ids.get(raw_dept)
        if nid is None:
            node = org.find_node_by_name_or_alias(scene, raw_dept)
            if node is not None:
                nid = node.id
                dept_node_ids[raw_dept] = nid
        if nid is not None and nid in id_to_node:
            it["department_name"] = id_to_node[nid].name
            it["_org_node_id"] = nid

    material_summaries: list[dict[str, Any]] = []
    if ingest_items:
        material_summaries = _ingest_by_department(
            session,
            scene=scene,
            path=path,
            file_store=file_store,
            items=items,
            actor=actor,
            replace=replace_materials,
        )

    suggestions = []
    rule_report: dict[str, Any] = {}
    if extract_rules:
        suggestions, rule_report = propose_rules_from_power_list(
            session,
            scene_id=scene.id,
            items=items,
            dept_node_ids=dept_node_ids,
            org_sections=sections,
            actor=actor,
        )

    parents = [i for i in items if not i.get("is_sub_item")]
    return {
        "source": parsed.get("source") or path.name,
        "format": parsed.get("format") or "",
        "sources": parsed.get("sources") or [],
        "sheets": parsed.get("sheets") or [],
        "org": org_result,
        "parse": {
            "section_count": len(sections),
            "item_count": len(items),
            "parent_count": len(parents),
            "sub_count": len(items) - len(parents),
            "dept_count": len({(i.get("department_name") or "") for i in parents if i.get("department_name")}),
            "confirm_count": sum(1 for i in items if i.get("needs_confirm")),
        },
        "materials": material_summaries,
        "rules": {
            "count": len(suggestions),
            "pending": sum(1 for s in suggestions if s.status == "pending"),
            "failed_gate": sum(1 for s in suggestions if s.status == "failed_gate"),
            "redundant": sum(1 for s in suggestions if s.status == "redundant"),
            "report": rule_report,
            "suggestion_ids": [s.id for s in suggestions],
        },
    }


def _ingest_by_department(
    session: Session,
    *,
    scene: OrgScene,
    path: Path,
    file_store: FileStore,
    items: list[dict],
    actor: str,
    replace: bool,
) -> list[dict[str, Any]]:
    if path.is_dir():
        manifest = "\n".join(
            str(p.relative_to(path))
            for p in sorted(path.rglob("*"))
            if p.is_file() and not p.name.startswith("~$")
        ).encode("utf-8")
        raw = manifest
        store_name = f"{path.name or 'power_list_dir'}.manifest.txt"
    else:
        raw = path.read_bytes()
        store_name = path.name
    digest = hashlib.sha256(raw).hexdigest()
    storage = file_store.save(f"scene_{scene.id}/power_list/{store_name}", raw)

    by_node: dict[int, list[dict]] = {}
    for it in items:
        nid = it.get("_org_node_id")
        if not nid:
            continue
        by_node.setdefault(int(nid), []).append(it)

    summaries: list[dict[str, Any]] = []
    for org_node_id, rows in sorted(by_node.items(), key=lambda x: x[0]):
        node = session.get(OrgNode, org_node_id)
        if node is None or node.scene_id != scene.id:
            continue
        existing = (
            session.query(Material)
            .filter_by(scene_id=scene.id, org_node_id=org_node_id, material_type="duty_list")
            .order_by(Material.id.desc())
            .first()
        )
        if existing is not None and replace:
            for old in session.query(DutyItem).filter_by(material_id=existing.id).all():
                session.delete(old)
            existing.filename = store_name
            existing.storage_path = storage
            existing.content_sha256 = digest
            existing.version += 1
            existing.status = "parsed"
            existing.org_path = node.path_cache
            existing.level_type = node.level_type
            existing.department_name = node.name
            material = existing
            session.flush()
            session.add(
                MaterialVersion(
                    material_id=material.id,
                    version=material.version,
                    filename=store_name,
                    storage_path=storage,
                    item_snapshot=[],
                    note=f"第{material.version}版·权责清单",
                )
            )
            session.flush()
        elif existing is not None and not replace:
            summaries.append(
                {
                    "org_node_id": org_node_id,
                    "department": node.name,
                    "material_id": existing.id,
                    "item_count": session.query(DutyItem).filter_by(material_id=existing.id).count(),
                    "skipped": True,
                    "reason": "已有材料，未替换",
                }
            )
            continue
        else:
            material = Material(
                scene_id=scene.id,
                batch_id=None,
                department_name=node.name,
                org_node_id=org_node_id,
                org_path=node.path_cache,
                level_type=node.level_type,
                content_sha256=digest,
                uploaded_by=actor,
                filename=store_name,
                storage_path=storage,
                status="parsed",
                version=1,
                precheck_report={},
                material_type="duty_list",
            )
            session.add(material)
            session.flush()
            session.add(
                MaterialVersion(
                    material_id=material.id,
                    version=1,
                    filename=store_name,
                    storage_path=storage,
                    item_snapshot=[],
                    note="权责清单初版",
                )
            )

        written = 0
        for row in rows:
            payload = {k: row.get(k) or (False if k == "needs_confirm" else "") for k in _ITEM_FIELDS}
            payload["needs_confirm"] = bool(row.get("needs_confirm"))
            payload["department_name"] = node.name
            payload["role"] = payload.get("role") or "主责"
            item = DutyItem(
                scene_id=scene.id,
                batch_id=None,
                material_id=material.id,
                org_node_id=org_node_id,
                org_path=node.path_cache,
                **payload,
            )
            session.add(item)
            written += 1
        session.flush()
        cur = (
            session.query(MaterialVersion)
            .filter_by(material_id=material.id, version=material.version)
            .one_or_none()
        )
        if cur is not None:
            snap_items = (
                session.query(DutyItem).filter_by(material_id=material.id).all()
            )
            cur.item_snapshot = [
                {
                    "seq": i.seq,
                    "department_name": i.department_name,
                    "office_name": i.office_name,
                    "matter_title": i.matter_title,
                    "duty_text": i.duty_text,
                    "role": i.role,
                    "basis": i.basis,
                    "remark": i.remark,
                    "source_ref": i.source_ref,
                }
                for i in snap_items
            ]
        summaries.append(
            {
                "org_node_id": org_node_id,
                "department": node.name,
                "material_id": material.id,
                "item_count": written,
                "skipped": False,
            }
        )
    return summaries
