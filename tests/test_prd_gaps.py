"""PRD 首期缺口补齐回归。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_pending_item_edit_confirm(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.adapters import LocalFileStore
    from common.models import AuditBatch, DutyItem, make_session_factory
    from ingest.csv_parser import CsvDutyParser
    from ingest.service import IngestService
    from org.service import OrgService
    from review.service import ReviewService

    sample = ROOT / "docs" / "samples" / "army-military-region"
    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'p.db').as_posix()}")
    with SessionLocal() as session:
        scene = OrgService(session).ensure_scene("army-military-region", "军区", False)
        OrgService(session).import_directory_csv(scene, sample / "org" / "organization-directory.csv")
        batch = AuditBatch(scene_id=scene.id, name="p")
        session.add(batch)
        session.flush()
        IngestService(session, CsvDutyParser(), LocalFileStore(tmp_path / "f")).ingest_file(
            scene_id=scene.id,
            scene_code=scene.code,
            batch_id=batch.id,
            path=sample / "ground-truth" / "all-duties.csv",
        )
        item = DutyItem(
            scene_id=scene.id,
            batch_id=batch.id,
            department_name="",
            matter_title="",
            duty_text="",
            role="不明",
            needs_confirm=True,
            source_ref="manual#1",
        )
        session.add(item)
        session.flush()
        svc = ReviewService(session)
        svc.update_duty_item(
            item.id,
            {
                "department_name": "参谋部",
                "matter_title": "测试事项",
                "duty_text": "组织测试",
                "role": "主办",
            },
            actor="reviewer",
        )
        confirmed = svc.confirm_duty_item(item.id, actor="reviewer")
        assert confirmed.needs_confirm is False
        session.commit()


def test_green_severity_on_accept(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import AuditBatch, Finding, make_session_factory
    from org.service import OrgService
    from review.service import ReviewService

    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'g.db').as_posix()}")
    with SessionLocal() as session:
        scene = OrgService(session).ensure_scene("s", "s", False)
        batch = AuditBatch(scene_id=scene.id, name="g", status="reviewed_machine")
        session.add(batch)
        session.flush()
        f = Finding(
            batch_id=batch.id,
            finding_key="overlap:x",
            category="overlap",
            matter="x",
            summary="s",
            severity="red",
            needs_human=True,
        )
        session.add(f)
        session.flush()
        out = ReviewService(session).decide(f.id, "accepted", "ok", actor="reviewer")
        assert out.severity == "green"
        assert out.needs_human is False
        session.commit()


def test_docx_export_and_eval_and_plugins(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.adapters import LocalFileStore
    from common.models import AuditBatch, make_session_factory
    from eval.service import EvalService
    from ingest.csv_parser import CsvDutyParser
    from ingest.service import IngestService
    from orchestrator.pipeline import AuditPipeline
    from org.service import OrgService
    from plugins.registry import list_apps, list_material_types, list_ocr_adapters
    from report.builder import ReportBuilder
    from report.docx_export import markdown_to_docx_bytes

    assert any(a["code"] == "staffing_audit" for a in list_apps())
    assert any(m["code"] == "staffing_table" and not m["audit_supported"] for m in list_material_types())
    assert any(o["code"] == "paddle_ocr_stub" and not o["installed"] for o in list_ocr_adapters())

    sample = ROOT / "docs" / "samples" / "army-military-region"
    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'e.db').as_posix()}")
    with SessionLocal() as session:
        result = EvalService(session, ROOT).run_army_gold(framework_mounted=False, actor="tester")
        assert result["pass"] is True
        assert result["evidence_with_source"] > 0
        md = ReportBuilder(session).build_markdown(result["batch_id"])
        docx = markdown_to_docx_bytes(md)
        assert docx[:2] == b"PK"
        session.commit()


def test_rule_pack_and_framework_rollback(tmp_path):
    import sys
    import shutil

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory
    from framework.versions import FrameworkVersionStore
    from rules_gov.service import RulePackGov

    rules = tmp_path / "rules"
    rules.mkdir()
    src = ROOT / "rules" / "v1_structural.yaml"
    shutil.copy2(src, rules / "v1_structural.yaml")
    fw = tmp_path / "framework_config.yaml"
    fw.write_text(
        "scenes:\n  army-military-region:\n    mounted: true\n    version: v1\n    easy_cross_matters: [a]\n",
        encoding="utf-8",
    )
    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'r.db').as_posix()}")
    with SessionLocal() as session:
        gov = RulePackGov(session, rules)
        packs = gov.list_packs()
        assert packs
        snap = FrameworkVersionStore(session, fw).snapshot("army-military-region", note="t", actor="admin")
        # 改配置
        fw.write_text(
            "scenes:\n  army-military-region:\n    mounted: true\n    version: v2\n    easy_cross_matters: [b]\n",
            encoding="utf-8",
        )
        rolled = FrameworkVersionStore(session, fw).rollback(snap["file"], actor="admin")
        assert rolled["version"] == "v1"
        session.commit()


def test_vector_cluster_groups_near_titles():
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import DutyItem
    from duty_engine.vector_cluster import cluster_by_vector, cosine, embed_text

    a = embed_text("年度军事训练计划统筹拟制")
    b = embed_text("年度军事训练计划统筹")
    sim = cosine(a, b)
    assert sim > 0.3
    items = [
        DutyItem(id=1, scene_id=1, batch_id=1, department_name="A", matter_title="年度军事训练计划统筹拟制", duty_text="负责统筹", role="主办"),
        DutyItem(id=2, scene_id=1, batch_id=1, department_name="B", matter_title="年度军事训练计划统筹", duty_text="组织拟制", role="主办"),
    ]
    for i, it in enumerate(items, 1):
        it.id = i
    clusters = cluster_by_vector(items, threshold=min(0.5, sim - 1e-6))
    assert len(clusters) == 1
