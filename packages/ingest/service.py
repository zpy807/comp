from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import Session

from common.adapters import FileStore, Parser
from common.models import DutyItem, Material
from org.service import OrgService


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
    ) -> tuple[Material, list[DutyItem], list[str]]:
        raw = path.read_bytes()
        storage = self.file_store.save(f"scene_{scene_id}/batch_{batch_id}/{path.name}", raw)
        material = Material(
            scene_id=scene_id,
            batch_id=batch_id,
            department_name=department_hint,
            filename=path.name,
            storage_path=storage,
            status="parsed",
        )
        self.session.add(material)
        self.session.flush()

        warnings: list[str] = []
        rows = self.parser.parse(path, department_hint=department_hint)
        items: list[DutyItem] = []
        for row in rows:
            ok, _ = self.org.resolve_department_name(scene_code, row["department_name"])
            if not ok and row["department_name"]:
                warnings.append(f"部门名不在名录: {row['department_name']}")
                row["needs_confirm"] = True
            item = DutyItem(
                scene_id=scene_id,
                batch_id=batch_id,
                material_id=material.id,
                **row,
            )
            self.session.add(item)
            items.append(item)
        self.session.flush()
        return material, items, warnings
