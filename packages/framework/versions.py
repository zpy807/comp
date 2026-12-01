"""对照框架版本快照与回滚。"""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.orm import Session

from common.models import AuditEvent


class FrameworkVersionStore:
    def __init__(self, session: Session, config_path: Path):
        self.session = session
        self.config_path = config_path
        self.snap_dir = config_path.parent / "framework_snapshots"
        self.snap_dir.mkdir(parents=True, exist_ok=True)

    def _load(self) -> dict[str, Any]:
        if self.config_path.exists():
            return yaml.safe_load(self.config_path.read_text(encoding="utf-8")) or {}
        return {"scenes": {}}

    def snapshot(self, scene_code: str, note: str = "", actor: str = "system") -> dict:
        data = self._load()
        scene = data.get("scenes", {}).get(scene_code, {})
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        ver = scene.get("version") or "v0"
        name = f"{scene_code}_{ver}_{stamp}.yaml"
        path = self.snap_dir / name
        path.write_text(
            yaml.safe_dump({"scene_code": scene_code, "scene": scene, "note": note}, allow_unicode=True),
            encoding="utf-8",
        )
        # 同时备份整文件
        if self.config_path.exists():
            shutil.copy2(self.config_path, self.snap_dir / f"full_{stamp}.yaml")
        self.session.add(
            AuditEvent(
                actor=actor,
                action="framework_snapshot",
                detail={"scene_code": scene_code, "file": name, "note": note},
            )
        )
        self.session.flush()
        return {"file": name, "version": ver}

    def list_snapshots(self, scene_code: str | None = None) -> list[dict]:
        out = []
        for p in sorted(self.snap_dir.glob("*.yaml"), reverse=True):
            if p.name.startswith("full_"):
                continue
            if scene_code and not p.name.startswith(scene_code):
                continue
            try:
                data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            except Exception:
                data = {}
            out.append(
                {
                    "file": p.name,
                    "scene_code": data.get("scene_code"),
                    "version": (data.get("scene") or {}).get("version"),
                    "note": data.get("note") or "",
                    "path": str(p),
                }
            )
        return out

    def rollback(self, snapshot_file: str, actor: str = "admin") -> dict:
        path = self.snap_dir / snapshot_file
        if not path.exists():
            raise ValueError("snapshot not found")
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        scene_code = data.get("scene_code")
        scene = data.get("scene") or {}
        if not scene_code:
            raise ValueError("invalid snapshot")
        # 回滚前先快照当前
        self.snapshot(scene_code, note="rollback-before", actor=actor)
        full = self._load()
        full.setdefault("scenes", {})[scene_code] = scene
        self.config_path.write_text(yaml.safe_dump(full, allow_unicode=True, sort_keys=False), encoding="utf-8")
        self.session.add(
            AuditEvent(
                actor=actor,
                action="framework_rollback",
                detail={"scene_code": scene_code, "from_snapshot": snapshot_file, "version": scene.get("version")},
            )
        )
        self.session.flush()
        return {"scene_code": scene_code, "version": scene.get("version"), "mounted": scene.get("mounted")}
