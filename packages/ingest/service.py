from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import Session

from common.adapters import FileStore, Parser
from common.models import AuditBatch, AuditEvent, DutyItem, Material, MaterialVersion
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
