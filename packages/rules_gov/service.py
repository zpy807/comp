"""规则包治理：列出版本、切换生效、简易回滚（文件副本）。"""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.orm import Session

from common.models import AuditEvent


class RulePackGov:
    def __init__(self, session: Session, rules_dir: Path):
        self.session = session
        self.rules_dir = rules_dir
        self.active_pointer = rules_dir / "ACTIVE"
        self.archive = rules_dir / "archive"
        self.archive.mkdir(parents=True, exist_ok=True)

    def list_packs(self) -> list[dict[str, Any]]:
        active = self.current_active()
        packs = []
        for p in sorted(self.rules_dir.glob("*.yaml")):
            if p.name == "framework_config.yaml":
                continue
            meta = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            packs.append(
                {
                    "file": p.name,
                    "version": meta.get("version") or p.stem,
                    "description": meta.get("description") or "",
                    "active": p.name == active,
                    "path": str(p),
                }
            )
        for p in sorted(self.archive.glob("*.yaml")):
            meta = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            packs.append(
                {
                    "file": f"archive/{p.name}",
                    "version": meta.get("version") or p.stem,
                    "description": meta.get("description") or "归档",
                    "active": False,
                    "path": str(p),
                    "archived": True,
                }
            )
        return packs

    def current_active(self) -> str:
        if self.active_pointer.exists():
            return self.active_pointer.read_text(encoding="utf-8").strip() or "v1_structural.yaml"
        return "v1_structural.yaml"

    def active_path(self) -> Path:
        name = self.current_active()
        path = self.rules_dir / name
        if not path.exists():
            path = self.rules_dir / "v1_structural.yaml"
        return path

    def activate(self, filename: str, actor: str = "admin") -> dict:
        src = self.rules_dir / filename
        if not src.exists():
            # 允许从 archive 恢复
            src = self.archive / Path(filename).name
        if not src.exists():
            raise ValueError(f"rule pack not found: {filename}")
        # 归档当前生效副本
        current = self.active_path()
        if current.exists():
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
            dest = self.archive / f"{current.stem}_{stamp}.yaml"
            shutil.copy2(current, dest)
        target_name = src.name if src.parent == self.rules_dir else "v1_structural.yaml"
        if src.parent == self.archive:
            shutil.copy2(src, self.rules_dir / "v1_structural.yaml")
            target_name = "v1_structural.yaml"
        elif src.name != "v1_structural.yaml":
            # 非默认文件：写入 ACTIVE 指针即可（流水线读 active_path）
            pass
        self.active_pointer.write_text(target_name, encoding="utf-8")
        meta = yaml.safe_load((self.rules_dir / target_name).read_text(encoding="utf-8")) or {}
        self.session.add(
            AuditEvent(
                actor=actor,
                action="rule_pack_activate",
                detail={"file": target_name, "version": meta.get("version"), "from": filename},
            )
        )
        self.session.flush()
        return {"active": target_name, "version": meta.get("version")}

    def get_pack(self, filename: str | None = None) -> dict:
        path = self.rules_dir / (filename or self.current_active())
        if not path.exists():
            path = self.active_path()
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return {"file": path.name, "content": data, "raw": path.read_text(encoding="utf-8")}
