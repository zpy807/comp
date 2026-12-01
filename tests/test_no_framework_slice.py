from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from common.adapters import LocalFileStore
from common.models import AuditBatch, make_session_factory
from eval.gold import compare_to_expected
from ingest.csv_parser import CsvDutyParser
from ingest.service import IngestService
from orchestrator.pipeline import AuditPipeline
from org.service import OrgService


def test_army_sample_works_without_framework(tmp_path: Path):
    sample = ROOT / "docs" / "samples" / "army-military-region"
    db = tmp_path / "test.db"
    SessionLocal = make_session_factory(f"sqlite:///{db.as_posix()}")

    with SessionLocal() as session:
        org = OrgService(session)
        scene = org.ensure_scene("army-military-region", "示例·某陆军军区", framework_mounted=False)
        org.import_directory_csv(scene, sample / "org" / "organization-directory.csv")
        batch = AuditBatch(scene_id=scene.id, name="t", framework_mounted=False, rule_pack_version="v1")
        session.add(batch)
        session.flush()

        ingest = IngestService(session, CsvDutyParser(), LocalFileStore(tmp_path / "files"))
        _, items, *_ = ingest.ingest_file(
            scene_id=scene.id,
            scene_code=scene.code,
            batch_id=batch.id,
            path=sample / "ground-truth" / "all-duties.csv",
        )
        assert len(items) > 20

        findings = AuditPipeline(session, ROOT / "rules" / "v1_structural.yaml").run_batch(batch.id)
        assert batch.framework_mounted is False
        assert batch.framework_version is None

        cats = {f.category for f in findings}
        assert "overlap" in cats
        assert "vague" in cats
        assert "broken_handoff" in cats
        # 邻接覆盖可检出消防遗漏，不依赖对照框架挂载
        assert "omission" in cats
        assert any("消防" in (f.matter or "") for f in findings)

        score = compare_to_expected(
            [
                {
                    "category": f.category,
                    "matter": f.matter,
                    "summary": f.summary,
                    "departments": f.departments,
                }
                for f in findings
            ],
            sample / "ground-truth" / "expected-findings.csv",
        )
        assert "F01" in score["hit"]
        assert "F02" in score["hit"]
        assert "F10" in score["hit"]
        assert "F11" in score["hit"]
        assert score["miss"] == []
