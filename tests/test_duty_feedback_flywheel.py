"""P8：飞轮从驳回生成建议；不确认不改正式规则；可停用。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULE_PACK = ROOT / "rules" / "v1_structural.yaml"


def _scene_with_coverage_and_reject(session):
    from common.models import AuditReview, DutyItem, FeedbackEvent, Material
    from orchestrator.pipeline import AuditPipeline
    from org.service import OrgService, upsert_review_rule
    from review.service import ReviewService

    org = OrgService(session)
    scene = org.ensure_scene("fly", "飞轮场景")
    root = org.create_node(scene.code, code="r", name="根", level_type="root")
    a = org.create_node(
        scene.code, code="a", name="参谋部", level_type="department", parent_id=root.id
    )
    b = org.create_node(
        scene.code, code="b", name="后勤", level_type="department", parent_id=root.id
    )
    upsert_review_rule(
        session,
        scene_id=scene.id,
        rule_key="coverage.fire",
        version="v1",
        name="消防",
        check_type="coverage",
        scope_level="*",
        scope_dept_ids=[],
        scope_all_in_level=False,
        definition={"coverage_matters": ["营区消防设施维护与演练组织"]},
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
    session.add_all(
        [
            DutyItem(
                scene_id=scene.id,
                material_id=ma.id,
                org_node_id=a.id,
                department_name=a.name,
                matter_title="战备值班",
                duty_text="战备",
                role="主办",
                source_ref="a#1",
            ),
            DutyItem(
                scene_id=scene.id,
                material_id=mb.id,
                org_node_id=b.id,
                department_name=b.name,
                matter_title="被装",
                duty_text="被装",
                role="主办",
                source_ref="b#1",
            ),
        ]
    )
    review = AuditReview(
        scene_id=scene.id, name="r1", material_ids=[ma.id, mb.id], status="ready"
    )
    session.add(review)
    session.flush()
    findings = AuditPipeline(session, RULE_PACK).run_review(review.id)
    cov = [f for f in findings if f.source_kind == "coverage_rule"]
    assert cov
    svc = ReviewService(session)
    for f in cov:
        svc.decide(f.id, "rejected", note="本单位不适用", actor="reviewer")
    return scene, cov


def test_promote_creates_suggestion_but_does_not_change_rules(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import ReviewRule, make_session_factory
    from duty_engine.feedback import promote_feedback_to_suggestions

    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'f1.db').as_posix()}")
    with SessionLocal() as session:
        scene, _ = _scene_with_coverage_and_reject(session)
        before = (
            session.query(ReviewRule)
            .filter_by(scene_id=scene.id, check_type="coverage", enabled=True)
            .one()
        )
        matters_before = list((before.definition or {}).get("coverage_matters") or [])
        created = promote_feedback_to_suggestions(session, scene_id=scene.id, min_count=1)
        session.commit()
        assert created
        assert all(s.status == "pending" for s in created)
        after = session.get(ReviewRule, before.id)
        assert list((after.definition or {}).get("coverage_matters") or []) == matters_before


def test_accept_retire_removes_coverage_matter(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import ReviewRule, make_session_factory
    from duty_engine.feedback import (
        decide_flywheel_suggestion,
        promote_feedback_to_suggestions,
    )

    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'f2.db').as_posix()}")
    with SessionLocal() as session:
        scene, _ = _scene_with_coverage_and_reject(session)
        created = promote_feedback_to_suggestions(session, scene_id=scene.id, min_count=1)
        sug = created[0]
        decide_flywheel_suggestion(
            session, sug.id, action="accept", actor="admin", note="收回"
        )
        session.commit()
        rules = (
            session.query(ReviewRule)
            .filter_by(scene_id=scene.id, check_type="coverage")
            .all()
        )
        enabled = [r for r in rules if r.enabled]
        # 唯一事项被收回后规则应停用
        assert not enabled


def test_disable_feedback_cancels_pending_suggestion(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import FeedbackEvent, RuleSuggestion, make_session_factory
    from duty_engine.feedback import (
        disable_feedback_learning,
        promote_feedback_to_suggestions,
    )

    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'f3.db').as_posix()}")
    with SessionLocal() as session:
        scene, _ = _scene_with_coverage_and_reject(session)
        created = promote_feedback_to_suggestions(session, scene_id=scene.id, min_count=1)
        sug = created[0]
        ev = session.get(FeedbackEvent, sug.created_from_feedback_id)
        disable_feedback_learning(session, ev.id)
        session.commit()
        sug2 = session.get(RuleSuggestion, sug.id)
        assert sug2.status == "rejected"
        assert ev.promotion_status == "disabled"
