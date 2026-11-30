from __future__ import annotations

import csv
from pathlib import Path

from sqlalchemy.orm import Session

from common.models import Department, OrgScene


class OrgService:
    def __init__(self, session: Session):
        self.session = session

    def ensure_scene(self, code: str, name: str, framework_mounted: bool = False) -> OrgScene:
        scene = self.session.query(OrgScene).filter_by(code=code).one_or_none()
        if scene is None:
            scene = OrgScene(code=code, name=name, framework_mounted=framework_mounted)
            self.session.add(scene)
            self.session.flush()
        else:
            scene.name = name
            scene.framework_mounted = framework_mounted
            if not framework_mounted:
                scene.framework_version = None
        return scene

    def import_directory_csv(self, scene: OrgScene, csv_path: Path) -> int:
        self.session.query(Department).filter_by(scene_id=scene.id).delete()
        count = 0
        with csv_path.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                self.session.add(
                    Department(
                        scene_id=scene.id,
                        code=(row.get("编码") or "").strip(),
                        name=(row.get("名称") or "").strip(),
                        dept_type=(row.get("类型") or "").strip(),
                        parent_name=(row.get("隶属") or "").strip(),
                        summary=(row.get("职能概要") or "").strip(),
                    )
                )
                count += 1
        self.session.flush()
        return count

    def list_departments(self, scene_code: str) -> list[Department]:
        scene = self.session.query(OrgScene).filter_by(code=scene_code).one()
        return list(self.session.query(Department).filter_by(scene_id=scene.id).all())

    def resolve_department_name(self, scene_code: str, name: str) -> tuple[bool, str]:
        depts = self.list_departments(scene_code)
        names = {d.name for d in depts}
        if name in names:
            return True, name
        return False, name
