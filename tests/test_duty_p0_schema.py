"""P0：新表可建库；旧 batch 链路仍可写入。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_new_tables_exist_and_old_batch_still_works(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import (
        AuditBatch,
        AuditReview,
        DutyItem,
        FeedbackEvent,
        Finding,
        Material,
        OrgNode,
        ReviewRule,
        RuleSuggestion,
        WorkTopic,
        make_session_factory,
    )
    from org.service import OrgService

    db = tmp_path / "p0.db"
    SessionLocal = make_session_factory(f"sqlite:///{db.as_posix()}")
    with SessionLocal() as session:
        org = OrgService(session)
        scene = org.ensure_scene("p0", "P0场景")
        root = org.create_node(scene.code, code="r", name="根", level_type="root")
        dept = org.create_node(
            scene.code, code="d1", name="部门甲", level_type="department", parent_id=root.id
        )
        rule = ReviewRule(
            scene_id=scene.id,
            rule_key="vague.demo",
            version="v1",
            name="演示",
            check_type="vague",
            scope_level="*",
            enabled=True,
            definition={},
        )
        session.add(rule)
        batch = AuditBatch(scene_id=scene.id, name="旧批次", rule_pack_version="v1")
        session.add(batch)
        session.flush()
        mat = Material(
            scene_id=scene.id,
            batch_id=batch.id,
            department_name="部门甲",
            org_node_id=dept.id,
            org_path=dept.path_cache,
            level_type="department",
            filename="a.docx",
        )
        session.add(mat)
        session.flush()
        item = DutyItem(
            scene_id=scene.id,
            batch_id=batch.id,
            material_id=mat.id,
            org_node_id=dept.id,
            department_name="部门甲",
            matter_title="事项",
            duty_text="正文",
            role="主办",
        )
        session.add(item)
        review = AuditReview(
            scene_id=scene.id,
            name="新联审",
            material_ids=[mat.id],
            status="draft",
        )
        session.add(review)
        session.flush()
        finding = Finding(
            batch_id=batch.id,
            audit_review_id=review.id,
            finding_key="k1",
            category="overlap",
            matter="事项",
            summary="争主",
        )
        session.add(finding)
        session.add(
            RuleSuggestion(
                scene_id=scene.id,
                source="manual",
                check_type="coverage",
                proposed_scope_level="*",
                definition={"coverage_matters": ["消防"]},
                source_refs=[{"ref": "kb:1"}],
                status="pending",
            )
        )
        session.add(
            FeedbackEvent(
                scene_id=scene.id,
                audit_review_id=review.id,
                action="accept_finding",
                reason="确认",
                learnable=True,
            )
        )
        session.add(WorkTopic(scene_id=scene.id, title="消防演练", status="gap"))
        session.commit()

        assert session.query(OrgNode).count() >= 2
        assert session.query(ReviewRule).count() == 1
        assert session.query(AuditBatch).count() == 1
        assert session.query(AuditReview).count() == 1
        assert session.query(Finding).filter_by(batch_id=batch.id).one().audit_review_id == review.id
