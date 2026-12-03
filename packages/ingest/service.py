from __future__ import annotations

import hashlib
from pathlib import Path

from sqlalchemy.orm import Session

from common.adapters import FileStore, Parser
from common.models import AuditBatch, AuditEvent, DutyItem, Material, MaterialVersion, OrgNode
from ingest.diff import diff_item_snapshots
from org.service import OrgService


def _snapshot(items: list[DutyItem]) -> list[dict]:
    return [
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
        for i in items
    ]


class IngestService:
    def __init__(self, session: Session, parser: Parser, file_store: FileStore):
        self.session = session
        self.parser = parser
        self.file_store = file_store
        self.org = OrgService(session)

    def ingest_file(
        self,
        *,
        scene_id: int,
        scene_code: str,
        batch_id: int,
        path: Path,
        department_hint: str = "",
        actor: str = "system",
        replace_department: bool = False,
    ) -> tuple[Material, list[DutyItem], list[str], dict | None]:
        raw = path.read_bytes()
        storage = self.file_store.save(f"scene_{scene_id}/batch_{batch_id}/{path.name}", raw)

        batch = self.session.get(AuditBatch, batch_id)
        existing_material = None
        version_diff = None
        if department_hint:
            existing_material = (
                self.session.query(Material)
                .filter_by(batch_id=batch_id, department_name=department_hint, material_type="duty_list")
                .order_by(Material.id.desc())
                .first()
            )

        if existing_material is not None and replace_department:
            old_items = (
                self.session.query(DutyItem)
                .filter_by(batch_id=batch_id, material_id=existing_material.id)
                .all()
            )
            snap = _snapshot(old_items)
            # 固化当前版本快照（不新建同版本行）
            cur_ver = (
                self.session.query(MaterialVersion)
                .filter_by(material_id=existing_material.id, version=existing_material.version)
                .one_or_none()
            )
            if cur_ver is None:
                cur_ver = MaterialVersion(
                    material_id=existing_material.id,
                    version=existing_material.version,
                    filename=existing_material.filename,
                    storage_path=existing_material.storage_path,
                    note="改稿前快照",
                )
                self.session.add(cur_ver)
            cur_ver.item_snapshot = snap
            cur_ver.filename = existing_material.filename
            cur_ver.storage_path = existing_material.storage_path
            for it in old_items:
                self.session.delete(it)
            existing_material.filename = path.name
            existing_material.storage_path = storage
            existing_material.version += 1
            existing_material.status = "parsed"
            material = existing_material
            self.session.flush()
            self.session.add(
                MaterialVersion(
                    material_id=material.id,
                    version=material.version,
                    filename=path.name,
                    storage_path=storage,
                    item_snapshot=[],
                    note=f"第{material.version}版",
                )
            )
            self.session.flush()
        else:
            material = Material(
                scene_id=scene_id,
                batch_id=batch_id,
                department_name=department_hint,
                filename=path.name,
                storage_path=storage,
                status="parsed",
                version=1,
            )
            self.session.add(material)
            self.session.flush()
            self.session.add(
                MaterialVersion(
                    material_id=material.id,
                    version=1,
                    filename=path.name,
                    storage_path=storage,
                    item_snapshot=[],
                    note="初版",
                )
            )

        warnings: list[str] = []
        rows = self.parser.parse(path, department_hint=department_hint)
        items: list[DutyItem] = []
        for row in rows:
            ok, _ = self.org.resolve_department_name(scene_code, row["department_name"])
            if not ok and row["department_name"]:
                warnings.append(f"部门名不在名录: {row['department_name']}")
                row["needs_confirm"] = True
            if not material.department_name and row.get("department_name"):
                material.department_name = row["department_name"]
            item = DutyItem(
                scene_id=scene_id,
                batch_id=batch_id,
                material_id=material.id,
                **{k: row[k] for k in (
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
                )}
            )
            self.session.add(item)
            items.append(item)
        self.session.flush()

        if existing_material is not None and replace_department and version_diff is None:
            prev = (
                self.session.query(MaterialVersion)
                .filter_by(material_id=material.id, version=material.version - 1)
                .one_or_none()
            )
            if prev and prev.item_snapshot:
                version_diff = diff_item_snapshots(prev.item_snapshot, _snapshot(items))

        # 更新当前版本快照
        cur = (
            self.session.query(MaterialVersion)
            .filter_by(material_id=material.id, version=material.version)
            .one_or_none()
        )
        if cur is None:
            cur = MaterialVersion(
                material_id=material.id,
                version=material.version,
                filename=material.filename,
                storage_path=material.storage_path,
            )
            self.session.add(cur)
        cur.item_snapshot = _snapshot(items)
        cur.filename = material.filename
        cur.storage_path = material.storage_path

        if batch is not None and batch.status in {"draft", "open", ""}:
            batch.status = "ingested"

        self.session.add(
            AuditEvent(
                batch_id=batch_id,
                actor=actor,
                action="ingest_file",
                detail={
                    "material_id": material.id,
                    "filename": path.name,
                    "item_count": len(items),
                    "version": material.version,
                    "warnings": warnings[:20],
                },
            )
        )
        self.session.flush()
        return material, items, warnings, version_diff

    def ingest_for_org_node(
        self,
        *,
        scene_id: int,
        scene_code: str,
        org_node_id: int,
        path: Path,
        actor: str = "system",
        replace: bool = False,
    ) -> tuple[Material, list[DutyItem], list[str], dict | None]:
        """新路径：必须指定组织树节点；不依赖 batch_id。"""
        node = self.session.get(OrgNode, org_node_id)
        if node is None or node.scene_id != scene_id:
            raise ValueError("组织节点不存在或不属于当前组织结构")
        if not node.enabled:
            raise ValueError("组织节点已停用，请改选归属")

        department_hint = node.name
        rows = self.parser.parse(path, department_hint=department_hint)
        filtered: list[dict] = []
        for row in rows:
            raw_dept = (row.get("department_name") or "").strip()
            if raw_dept and raw_dept != department_hint:
                continue
            item_row = dict(row)
            item_row["department_name"] = department_hint
            filtered.append(item_row)
        if not filtered:
            raise ValueError(f"文件中没有与「{department_hint}」匹配的职责行")

        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        storage = self.file_store.save(
            f"scene_{scene_id}/node_{org_node_id}/{path.name}", raw
        )
        existing_material = (
            self.session.query(Material)
            .filter_by(
                scene_id=scene_id,
                org_node_id=org_node_id,
                material_type="duty_list",
            )
            .order_by(Material.id.desc())
            .first()
        )
        version_diff = None
        if existing_material is not None and replace:
            old_items = (
                self.session.query(DutyItem)
                .filter_by(material_id=existing_material.id)
                .all()
            )
            snap = _snapshot(old_items)
            cur_ver = (
                self.session.query(MaterialVersion)
                .filter_by(material_id=existing_material.id, version=existing_material.version)
                .one_or_none()
            )
            if cur_ver is None:
                cur_ver = MaterialVersion(
                    material_id=existing_material.id,
                    version=existing_material.version,
                    filename=existing_material.filename,
                    storage_path=existing_material.storage_path,
                    note="改稿前快照",
                )
                self.session.add(cur_ver)
            cur_ver.item_snapshot = snap
            for it in old_items:
                self.session.delete(it)
            existing_material.filename = path.name
            existing_material.storage_path = storage
            existing_material.content_sha256 = digest
            existing_material.version += 1
            existing_material.status = "parsed"
            existing_material.org_path = node.path_cache
            existing_material.level_type = node.level_type
            material = existing_material
            self.session.flush()
            self.session.add(
                MaterialVersion(
                    material_id=material.id,
                    version=material.version,
                    filename=path.name,
                    storage_path=storage,
                    item_snapshot=[],
                    note=f"第{material.version}版",
                )
            )
            self.session.flush()
        else:
            material = Material(
                scene_id=scene_id,
                batch_id=None,
                department_name=department_hint,
                org_node_id=org_node_id,
                org_path=node.path_cache,
                level_type=node.level_type,
                content_sha256=digest,
                uploaded_by=actor,
                filename=path.name,
                storage_path=storage,
                status="parsed",
                version=1,
                precheck_report={},
            )
            self.session.add(material)
            self.session.flush()
            self.session.add(
                MaterialVersion(
                    material_id=material.id,
                    version=1,
                    filename=path.name,
                    storage_path=storage,
                    item_snapshot=[],
                    note="初版",
                )
            )

        warnings: list[str] = []
        items: list[DutyItem] = []
        for row in filtered:
            item = DutyItem(
                scene_id=scene_id,
                batch_id=None,
                material_id=material.id,
                org_node_id=org_node_id,
                org_path=node.path_cache,
                seq=row.get("seq") or "",
                department_name=department_hint,
                office_name=row.get("office_name") or "",
                matter_title=row.get("matter_title") or "",
                duty_text=row.get("duty_text") or "",
                role=row.get("role") or "不明",
                basis=row.get("basis") or "",
                remark=row.get("remark") or "",
                source_ref=row.get("source_ref") or "",
                needs_confirm=bool(row.get("needs_confirm")),
            )
            self.session.add(item)
            items.append(item)
        self.session.flush()

        if existing_material is not None and replace:
            prev = (
                self.session.query(MaterialVersion)
                .filter_by(material_id=material.id, version=material.version - 1)
                .one_or_none()
            )
            if prev and prev.item_snapshot:
                version_diff = diff_item_snapshots(prev.item_snapshot, _snapshot(items))

        cur = (
            self.session.query(MaterialVersion)
            .filter_by(material_id=material.id, version=material.version)
            .one_or_none()
        )
        if cur is None:
            cur = MaterialVersion(
                material_id=material.id,
                version=material.version,
                filename=material.filename,
                storage_path=material.storage_path,
            )
            self.session.add(cur)
        cur.item_snapshot = _snapshot(items)

        from duty_engine.precheck import run_material_precheck

        precheck = run_material_precheck(self.session, material.id)
        material.precheck_report = precheck
        if precheck.get("status") == "failed":
            material.status = "precheck_failed"
        elif precheck.get("status") == "needs_confirm":
            material.status = "parsed"
        else:
            material.status = "parsed"

        self.session.add(
            AuditEvent(
                batch_id=None,
                actor=actor,
                action="ingest_for_org_node",
                detail={
                    "material_id": material.id,
                    "org_node_id": org_node_id,
                    "filename": path.name,
                    "item_count": len(items),
                    "precheck": precheck.get("status"),
                },
            )
        )
        self.session.flush()
        return material, items, warnings, version_diff
