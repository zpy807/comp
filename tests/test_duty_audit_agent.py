"""联审智能体主路径 + 硬规则显式兜底。"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULE_PACK = ROOT / "rules" / "v1_structural.yaml"


def test_run_review_uses_audit_agent_mock(tmp_path, monkeypatch):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    monkeypatch.setenv("DUTY_LLM_ENABLED", "1")
    monkeypatch.setenv("DUTY_AUDIT_AGENT_MODE", "mock")
    monkeypatch.delenv("DUTY_LLM_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)

    from common.models import AuditReview, DutyItem, Finding, Material, make_session_factory
    from orchestrator.pipeline import AuditPipeline
    from org.service import OrgService, upsert_review_rule

    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'ag.db').as_posix()}")
    with SessionLocal() as session:
        org = OrgService(session)
        scene = org.ensure_scene("army", "军区")
        root = org.create_node(scene.code, code="r", name="军区", level_type="root")
        a = org.create_node(
            scene.code, code="a", name="参谋部", level_type="department", parent_id=root.id
        )
        b = org.create_node(
            scene.code, code="b", name="训练局", level_type="department", parent_id=root.id
        )
        upsert_review_rule(
            session,
            scene_id=scene.id,
            rule_key="overlap.star",
            version="v1",
            name="重叠",
            check_type="overlap",
            scope_level="*",
            scope_dept_ids=[],
            scope_all_in_level=False,
            definition={},
            enabled=True,
            owner_dept_id=root.id,
        )
        ma = Material(
            scene_id=scene.id,
            org_node_id=a.id,
            org_path=a.path_cache,
            level_type="department",
            filename="a.docx",
            storage_path="x",
            status="parsed",
            department_name=a.name,
        )
        mb = Material(
            scene_id=scene.id,
            org_node_id=b.id,
            org_path=b.path_cache,
            level_type="department",
            filename="b.docx",
            storage_path="y",
            status="parsed",
            department_name=b.name,
        )
        session.add_all([ma, mb])
        session.flush()
        matter = "年度军事训练计划统筹拟制"
        session.add_all(
            [
                DutyItem(
                    scene_id=scene.id,
                    material_id=ma.id,
                    org_node_id=a.id,
                    department_name=a.name,
                    matter_title=matter,
                    duty_text=f"{a.name}主办{matter}",
                    role="主办",
                    source_ref="a.docx#1",
                ),
                DutyItem(
                    scene_id=scene.id,
                    material_id=mb.id,
                    org_node_id=b.id,
                    department_name=b.name,
                    matter_title=matter,
                    duty_text=f"{b.name}主办{matter}",
                    role="主办",
                    source_ref="b.docx#1",
                ),
            ]
        )
        review = AuditReview(
            scene_id=scene.id,
            name="agent-review",
            material_ids=[ma.id, mb.id],
            status="ready",
        )
        session.add(review)
        session.flush()

        findings = AuditPipeline(session, RULE_PACK).run_review(review.id)
        session.commit()
        assert any(f.category == "overlap" for f in findings)
        assert all(f.source_kind != "hard_rule_fallback" for f in findings)
        session.refresh(review)
        assert review.model_version.startswith("mock")
        stages = [t.get("stage") for t in (review.pipeline_trace or [])]
        assert "audit_agent" in stages
        assert any(t.get("stage") == "audit_agent" and t.get("status") == "ok" for t in review.pipeline_trace)


def test_run_review_hard_rule_fallback_labeled(tmp_path, monkeypatch):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    monkeypatch.setenv("DUTY_LLM_ENABLED", "0")
    monkeypatch.setenv("DUTY_HARD_RULE_FALLBACK", "1")

    from common.models import AuditReview, DutyItem, Material, make_session_factory
    from orchestrator.pipeline import AuditPipeline
    from org.service import OrgService

    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'fb.db').as_posix()}")
    with SessionLocal() as session:
        org = OrgService(session)
        scene = org.ensure_scene("army2", "军区2")
        root = org.create_node(scene.code, code="r", name="军区", level_type="root")
        a = org.create_node(
            scene.code, code="a", name="参谋部", level_type="department", parent_id=root.id
        )
        b = org.create_node(
            scene.code, code="b", name="训练局", level_type="department", parent_id=root.id
        )
        ma = Material(
            scene_id=scene.id,
            org_node_id=a.id,
            org_path=a.path_cache,
            level_type="department",
            filename="a.docx",
            storage_path="x",
            status="parsed",
            department_name=a.name,
        )
        mb = Material(
            scene_id=scene.id,
            org_node_id=b.id,
            org_path=b.path_cache,
            level_type="department",
            filename="b.docx",
            storage_path="y",
            status="parsed",
            department_name=b.name,
        )
        session.add_all([ma, mb])
        session.flush()
        matter = "年度军事训练计划统筹拟制"
        session.add_all(
            [
                DutyItem(
                    scene_id=scene.id,
                    material_id=ma.id,
                    org_node_id=a.id,
                    department_name=a.name,
                    matter_title=matter,
                    duty_text=f"{a.name}主办{matter}",
                    role="主办",
                    source_ref="a.docx#1",
                ),
                DutyItem(
                    scene_id=scene.id,
                    material_id=mb.id,
                    org_node_id=b.id,
                    department_name=b.name,
                    matter_title=matter,
                    duty_text=f"{b.name}主办{matter}",
                    role="主办",
                    source_ref="b.docx#1",
                ),
            ]
        )
        review = AuditReview(
            scene_id=scene.id,
            name="fallback-review",
            material_ids=[ma.id, mb.id],
            status="ready",
        )
        session.add(review)
        session.flush()
        findings = AuditPipeline(session, RULE_PACK).run_review(review.id)
        session.commit()
        assert findings
        assert any(f.source_kind == "hard_rule_fallback" for f in findings)
        assert any("【硬规则兜底】" in (f.summary or "") for f in findings)
        session.refresh(review)
        assert review.model_version == "hard_rule_fallback"
        assert any(t.get("stage") == "hard_rule_fallback" for t in (review.pipeline_trace or []))


def test_power_list_llm_extract_mock_for_outline(tmp_path, monkeypatch):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    monkeypatch.setenv("DUTY_LLM_ENABLED", "1")
    monkeypatch.setenv("DUTY_AUDIT_AGENT_MODE", "mock")

    from docx import Document
    from duty_engine.power_list_llm_extract import enrich_power_list_parsed

    path = tmp_path / "outline.docx"
    doc = Document()
    doc.add_paragraph("县示例局")
    doc.add_paragraph("一、行政处罚")
    doc.add_paragraph("1. 本局主责对「对示例行为的处罚」实施行政处罚。")
    doc.add_paragraph("2. 配合做好有关专项工作。")
    doc.save(path)

    parsed = {"items": [], "format": "outline", "source": path.name}
    out = enrich_power_list_parsed(parsed, path, department_hint="县示例局")
    assert out["llm_extract"]["applied"] is True
    assert len(out["items"]) >= 1
