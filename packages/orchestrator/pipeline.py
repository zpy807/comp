from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import Session

from common.adapters import FrameworkStore, KnowledgeStore, NullFrameworkStore, NullKnowledgeStore
from common.models import AuditBatch, AuditEvent, DutyItem, Finding, OrgScene
from duty_engine.rules import StructuralRuleEngine


class AuditPipeline:
    """固定流水线：互核主裁判 → 可选框架增强 → 知识库补证据（不当裁判）。"""

    def __init__(
        self,
        session: Session,
        rule_pack_path: Path,
        framework_store: FrameworkStore | None = None,
        knowledge_store: KnowledgeStore | None = None,
    ):
        self.session = session
        self.engine = StructuralRuleEngine(rule_pack_path)
        self.framework_store = framework_store or NullFrameworkStore()
        self.knowledge_store = knowledge_store or NullKnowledgeStore()

    def run_batch(self, batch_id: int) -> list[Finding]:
        batch = self.session.get(AuditBatch, batch_id)
        if batch is None:
            raise ValueError(f"batch not found: {batch_id}")
        scene = self.session.get(OrgScene, batch.scene_id)
        assert scene is not None

        items = list(self.session.query(DutyItem).filter_by(batch_id=batch_id).all())

        mounted = bool(scene.framework_mounted and self.framework_store.is_mounted(scene.code))
        batch.framework_mounted = mounted
        batch.framework_version = self.framework_store.get_effective_version(scene.code) if mounted else None

        framework_matters = (
            self.framework_store.list_easy_cross_matters(scene.code) if mounted else None
        )
        rule_findings = self.engine.run(items, framework_matters=framework_matters)

        self.session.query(Finding).filter_by(batch_id=batch_id).delete()
        saved: list[Finding] = []
        for rf in rule_findings:
            evidence = list(rf.evidence)
            # 知识库只补证据，不改变类别/结论
            if rf.matter:
                kb_hits = self.knowledge_store.search(scene.code, rf.matter, limit=3)
                if kb_hits:
                    evidence.append({"knowledge_hits": kb_hits, "role": "supplement_only"})
            finding = Finding(
                batch_id=batch_id,
                finding_key=rf.finding_key,
                category=rf.category,
                matter=rf.matter,
                summary=rf.summary,
                departments=rf.departments,
                evidence=evidence,
                strategy=rf.strategy,
                confidence=rf.confidence,
            )
            self.session.add(finding)
            saved.append(finding)

        batch.status = "reviewed_machine"
        self.session.add(
            AuditEvent(
                batch_id=batch_id,
                action="pipeline_run",
                detail={
                    "item_count": len(items),
                    "finding_count": len(saved),
                    "framework_mounted": mounted,
                    "framework_version": batch.framework_version,
                    "rule_pack_version": batch.rule_pack_version,
                },
            )
        )
        self.session.flush()
        return saved
