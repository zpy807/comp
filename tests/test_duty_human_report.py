"""P5：人审门禁、飞轮日志、定稿报告哈希。"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RULE_PACK = ROOT / "rules" / "v1_structural.yaml"


def _prep_review(session):
    from common.models import AuditReview, DutyItem, Material
    from orchestrator.pipeline import AuditPipeline
    from org.service import OrgService, upsert_review_rule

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
    findings = AuditPipeline(session, RULE_PACK).run_review(review.id)
    return review, findings


def test_cannot_finalize_with_pending_human(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory
    from review.service import ReviewService

    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'h1.db').as_posix()}")
    with SessionLocal() as session:
        review, findings = _prep_review(session)
        assert findings
        with pytest.raises(ValueError, match="人审"):
            ReviewService(session).finalize_review(review.id)
        session.commit()


def test_decide_writes_feedback_and_finalize_report(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import FeedbackEvent, make_session_factory
    from report.builder import ReportBuilder
    from review.service import ReviewService

    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'h2.db').as_posix()}")
    reports = tmp_path / "reports"
    with SessionLocal() as session:
        review, findings = _prep_review(session)
        svc = ReviewService(session)
        for f in findings:
            if f.needs_human:
                svc.decide(f.id, "accepted", note="确认", actor="reviewer")
            else:
                svc.decide(f.id, "accepted", note="关闭", actor="reviewer")
        # 改判无理由应失败
        with pytest.raises(ValueError, match="理由"):
            svc.decide(findings[0].id, "revised", note="", actor="reviewer")

        fb = session.query(FeedbackEvent).filter_by(audit_review_id=review.id).all()
        assert fb

        svc.finalize_review(review.id, actor="approver")
        built = ReportBuilder(session).build_and_store_review_report(review.id, reports)
        review = svc.mark_review_finalized(
            review.id, manifest_sha256=built["manifest_sha256"], actor="approver"
        )
        session.commit()

        assert review.status == "finalized"
        md = built["markdown"]
        assert "仅内部审核使用" in md
        assert "一、审核概况" in md
        assert "二、材料读取质量" in md
        assert "三、职责重叠" in md
        assert "综合意见与建议" in md
        assert "人工复核记录" in md
        assert "附录" in md
        assert "策略通道" not in md
        verify = ReportBuilder(session).verify_review_report(review.id, reports)
        assert verify["ok"] is True


def test_decision_version_conflict(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory
    from review.service import ReviewService

    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'h3.db').as_posix()}")
    with SessionLocal() as session:
        _, findings = _prep_review(session)
        f = findings[0]
        svc = ReviewService(session)
        svc.decide(f.id, "accepted", note="ok", actor="a", expected_version=0)
        with pytest.raises(ValueError, match="版本冲突"):
            svc.decide(f.id, "rejected", note="no", actor="b", expected_version=0)
        session.commit()
