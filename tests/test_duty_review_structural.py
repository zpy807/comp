"""P4：勾选材料联审 + 硬检查；同输入双跑结果一致。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULE_PACK = ROOT / "rules" / "v1_structural.yaml"


def test_run_review_detects_overlap_and_is_stable(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import AuditReview, DutyItem, Finding, Material, make_session_factory
    from orchestrator.pipeline import AuditPipeline
    from org.service import OrgService, upsert_review_rule

    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'rev.db').as_posix()}")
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
            name="争主联审",
            material_ids=[ma.id, mb.id],
            status="ready",
        )
        session.add(review)
        session.flush()

        pipe = AuditPipeline(session, RULE_PACK)
        f1 = pipe.run_review(review.id)
        keys1 = sorted(x.finding_key for x in f1)
        session.commit()

        f2 = pipe.run_review(review.id)
        keys2 = sorted(x.finding_key for x in f2)
        session.commit()

        assert keys1 == keys2
        assert any(x.category == "overlap" for x in f2)
        assert session.query(Finding).filter_by(audit_review_id=review.id).count() == len(f2)
        session.refresh(review)
        assert review.status == "reviewed_machine"
        assert "semantic_cluster" in (review.skipped_stages or [])
