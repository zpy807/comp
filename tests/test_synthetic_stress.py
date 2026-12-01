"""自造压力场景 + 大学场景：必中 / 禁误报回归。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run_sample(session, tmp_path, *, scene_code: str, scene_name: str, sample_dir: Path):
    from common.adapters import LocalFileStore
    from common.models import AuditBatch
    from eval.synthetic import compare_synthetic
    from ingest.csv_parser import CsvDutyParser
    from ingest.service import IngestService
    from orchestrator.pipeline import AuditPipeline
    from org.service import OrgService

    org = OrgService(session)
    scene = org.ensure_scene(scene_code, scene_name, False)
    org.import_directory_csv(scene, sample_dir / "org" / "organization-directory.csv")
    batch = AuditBatch(scene_id=scene.id, name=f"{scene_code}-eval", rule_pack_version="v1")
    session.add(batch)
    session.flush()
    IngestService(session, CsvDutyParser(), LocalFileStore(tmp_path / "files")).ingest_file(
        scene_id=scene.id,
        scene_code=scene.code,
        batch_id=batch.id,
        path=sample_dir / "ground-truth" / "all-duties.csv",
    )
    findings = AuditPipeline(session, ROOT / "rules" / "v1_structural.yaml").run_batch(batch.id)
    score = compare_synthetic(
        [
            {
                "category": f.category,
                "matter": f.matter,
                "summary": f.summary,
                "departments": list(f.departments or []),
            }
            for f in findings
        ],
        sample_dir / "ground-truth" / "expected-findings.csv",
    )
    return findings, score


def test_synthetic_stress_required_and_forbidden(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory

    sample = ROOT / "docs" / "samples" / "synthetic-stress"
    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 's.db').as_posix()}")
    with SessionLocal() as session:
        findings, score = _run_sample(
            session,
            tmp_path,
            scene_code="synthetic-stress",
            scene_name="示例·综合机关压力场景",
            sample_dir=sample,
        )
        assert score["miss_required"] == [], score
        assert score["false_positive"] == [], score
        assert score["pass"] is True
        assert any(f.category == "omission" and "应急电源" in f.matter for f in findings)
        assert any(f.category == "overlap" for f in findings)
        session.commit()


def test_university_sample_core_hits(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory

    sample = ROOT / "docs" / "samples" / "university"
    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'u.db').as_posix()}")
    with SessionLocal() as session:
        findings, score = _run_sample(
            session,
            tmp_path,
            scene_code="university",
            scene_name="示例·某大学",
            sample_dir=sample,
        )
        assert "U01" in score["hit_required"], score
        assert "U02" in score["hit_required"], score
        assert "U03" in score["hit_required"], score
        assert score["false_positive"] == [], score
        session.commit()


def test_looks_like_lead_ignores_follow_host_wording():
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from types import SimpleNamespace

    from duty_engine.semantic import SemanticChannel

    item = SimpleNamespace(
        duty_text="按主办处室要求提供培训场地与器材保障。",
        matter_title="业务技能培训计划拟制",
    )
    assert SemanticChannel._looks_like_lead(item) is False
