from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.orm import Session

from common.models import AuditEvent, DutyItem
from common.platform_models import FrameworkChangeProposal, KbChunk, KnowledgeBase


def _utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class FrameworkProposalService:
    """根据知识库/职责条目提出框架增补建议；人确认后写入生效配置。"""

    def __init__(self, session: Session, config_path: Path):
        self.session = session
        self.config_path = config_path

    def propose_from_batch(self, scene_code: str, batch_id: int, actor: str = "system") -> list[FrameworkChangeProposal]:
        items = list(self.session.query(DutyItem).filter_by(batch_id=batch_id).all())
        existing = set(self._effective_matters(scene_code))
        titles = sorted({i.matter_title for i in items if i.matter_title})
        created: list[FrameworkChangeProposal] = []
        for title in titles:
            if title in existing:
                continue
            # 只对「多家出现」或「含易交叉词」的事项提建议，避免噪声
            depts = {i.department_name for i in items if i.matter_title == title}
            if len(depts) < 2 and not any(k in title for k in ("协调", "统筹", "安全", "经费", "训练")):
                continue
            p = FrameworkChangeProposal(
                scene_code=scene_code,
                proposal_type="add_matter",
                payload={"matter": title, "source": "batch", "batch_id": batch_id, "departments": sorted(depts)},
                proposed_by=actor,
            )
            self.session.add(p)
            created.append(p)
        self.session.flush()
        return created

    def propose_from_knowledge(self, scene_code: str, kb_id: int | None = None, actor: str = "system") -> list[FrameworkChangeProposal]:
        q = self.session.query(KbChunk)
        if kb_id is not None:
            q = q.filter_by(kb_id=kb_id)
        else:
            kb_ids = [
                k.id
                for k in self.session.query(KnowledgeBase).all()
                # scene 关联可选；无则扫全库摘要
            ]
            if kb_ids:
                q = q.filter(KbChunk.kb_id.in_(kb_ids))
        chunks = list(q.limit(200).all())
        existing = set(self._effective_matters(scene_code))
        created: list[FrameworkChangeProposal] = []
        seen: set[str] = set()
        for ch in chunks:
            text = (ch.content or "").strip()
            if len(text) < 8:
                continue
            # 取首行或前 40 字当候选事项名
            matter = text.splitlines()[0][:40].strip()
            if matter in existing or matter in seen:
                continue
            if not any(k in matter for k in ("职责", "负责", "组织", "协调", "审批", "保障", "训练")):
                continue
            seen.add(matter)
            p = FrameworkChangeProposal(
                scene_code=scene_code,
                proposal_type="add_matter",
                payload={"matter": matter, "source": "knowledge", "chunk_id": ch.id, "kb_id": ch.kb_id},
                proposed_by=actor,
            )
            self.session.add(p)
            created.append(p)
        self.session.flush()
        return created

    def list_proposals(self, scene_code: str, status: str | None = "pending") -> list[FrameworkChangeProposal]:
        q = self.session.query(FrameworkChangeProposal).filter_by(scene_code=scene_code)
        if status:
            q = q.filter_by(status=status)
        return list(q.order_by(FrameworkChangeProposal.id.desc()).all())

    def resolve(self, proposal_id: int, accept: bool, actor: str, note: str = "") -> FrameworkChangeProposal:
        p = self.session.get(FrameworkChangeProposal, proposal_id)
        if p is None:
            raise ValueError("proposal not found")
        if p.status != "pending":
            raise ValueError("proposal already resolved")
        p.status = "accepted" if accept else "rejected"
        p.resolved_by = actor
        p.resolve_note = note
        p.resolved_at = _utcnow()
        if accept:
            self._apply_to_config(p)
        self.session.add(
            AuditEvent(
                actor=actor,
                action="framework_proposal_resolve",
                detail={
                    "proposal_id": proposal_id,
                    "accept": accept,
                    "scene_code": p.scene_code,
                    "payload": p.payload,
                },
            )
        )
        self.session.flush()
        return p

    def _effective_matters(self, scene_code: str) -> list[str]:
        data = self._load_config()
        scene = data.get("scenes", {}).get(scene_code, {})
        return list(scene.get("easy_cross_matters") or [])

    def _load_config(self) -> dict[str, Any]:
        if self.config_path.exists():
            return yaml.safe_load(self.config_path.read_text(encoding="utf-8")) or {}
        return {"scenes": {}}

    def _apply_to_config(self, proposal: FrameworkChangeProposal) -> None:
        from framework.versions import FrameworkVersionStore

        # 生效前快照，支持回滚
        FrameworkVersionStore(self.session, self.config_path).snapshot(
            proposal.scene_code,
            note=f"before-accept-{proposal.id}",
            actor=proposal.resolved_by or "system",
        )
        data = self._load_config()
        scenes = data.setdefault("scenes", {})
        scene = scenes.setdefault(
            proposal.scene_code,
            {"mounted": True, "version": "v1-kb", "easy_cross_matters": []},
        )
        matters = list(scene.get("easy_cross_matters") or [])
        matter = (proposal.payload or {}).get("matter")
        if matter and matter not in matters:
            matters.append(matter)
        scene["easy_cross_matters"] = matters
        scene["mounted"] = True
        ver = scene.get("version") or "v1"
        # 递增小版本
        if "-kb." in str(ver):
            base, _, n = str(ver).rpartition(".")
            try:
                scene["version"] = f"{base}.{int(n) + 1}"
            except ValueError:
                scene["version"] = f"{ver}.1"
        elif str(ver).endswith("-kb"):
            scene["version"] = f"{ver}.1"
        else:
            scene["version"] = f"{ver}-kb.1"
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(
            yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
