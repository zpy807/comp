from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import Session

from common.adapters import LocalFileStore, NullKnowledgeStore
from common.models import AuditBatch, AuditEvent
from eval.gold import compare_to_expected
from framework.store import ConfigFrameworkStore
from ingest.csv_parser import CsvDutyParser
from ingest.service import IngestService
from orchestrator.pipeline import AuditPipeline
from org.service import OrgService


class EvalService:
    """金标评测台：重跑样例对照 expected-findings。"""

    def __init__(self, session: Session, root: Path):
        self.session = session
        self.root = root
        self.sample = root / "docs" / "samples" / "army-military-region"
        self.rule_pack = root / "rules" / "v1_structural.yaml"

    def run_army_gold(self, *, framework_mounted: bool = False, actor: str = "system") -> dict:
        org_csv = self.sample / "org" / "organization-directory.csv"
        duties = self.sample / "ground-truth" / "all-duties.csv"
        expected = self.sample / "ground-truth" / "expected-findings.csv"
        files = self.root / "data" / "eval_files"
        files.mkdir(parents=True, exist_ok=True)

        org = OrgService(self.session)
        scene = org.ensure_scene(
            "army-military-region",
            "示例·某陆军军区",
            framework_mounted=framework_mounted,
        )
        org.import_directory_csv(scene, org_csv)
        batch = AuditBatch(
            scene_id=scene.id,
            name=f"金标评测-{'有框架' if framework_mounted else '无框架'}",
            rule_pack_version="v1",
            framework_mounted=framework_mounted,
        )
        self.session.add(batch)
        self.session.flush()
        IngestService(self.session, CsvDutyParser(), LocalFileStore(files)).ingest_file(
            scene_id=scene.id,
            scene_code=scene.code,
            batch_id=batch.id,
            path=duties,
            actor=actor,
        )
        fw = ConfigFrameworkStore(self.root / "rules" / "framework_config.yaml")
        findings = AuditPipeline(
            self.session,
            self.rule_pack,
            framework_store=fw,
            knowledge_store=NullKnowledgeStore(),
        ).run_batch(batch.id, actor=actor)
        score = compare_to_expected(
            [
                {
                    "category": f.category,
                    "matter": f.matter,
                    "summary": f.summary,
                    "departments": list(f.departments or []),
                }
                for f in findings
            ],
            expected,
        )
        # 邻接覆盖可无框架命中 F02；硬项 F01/F10/F11 必须中
        required_ok = (
            "F01" in score["hit"]
            and "F10" in score["hit"]
            and "F11" in score["hit"]
            and "F02" in score["hit"]
            and not score["miss"]
        )
        result = {
            "batch_id": batch.id,
            "framework_mounted": framework_mounted,
            "finding_count": len(findings),
            "gold": score,
            "pass": required_ok,
            "evidence_with_source": sum(
                1
                for f in findings
                if any(isinstance(e, dict) and e.get("source_ref") for e in (f.evidence or []))
            ),
        }
        self.session.add(
            AuditEvent(
                batch_id=batch.id,
                actor=actor,
                action="eval_gold_run",
                detail=result,
            )
        )
        self.session.flush()
        return result
