"""P6：工作覆盖检查 + 知识补证不改结论类型。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULE_PACK = ROOT / "rules" / "v1_structural.yaml"


class _FakeKb:
    def search(self, scene_code: str, query: str, limit: int = 5):
        return [{"text": f"历史口径：{query}", "meta": {"citation": "kb:1"}}]


def _two_dept_review(session, *, with_coverage: bool):
    from common.models import AuditReview, DutyItem, Material
    from org.service import OrgService, upsert_review_rule

    org = OrgService(session)
    scene = org.ensure_scene("army", "军区")
    root = org.create_node(scene.code, code="r", name="军区", level_type="root")
    a = org.create_node(
        scene.code, code="a", name="参谋部", level_type="department", parent_id=root.id
    )
    b = org.create_node(
        scene.code, code="b", name="后勤保障部", level_type="department", parent_id=root.id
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
    if with_coverage:
        upsert_review_rule(
            session,
            scene_id=scene.id,
            rule_key="coverage.fire",
            version="v1",
            name="消防覆盖",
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
    # 只有普通事项，没有消防主责
    session.add_all(
        [
            DutyItem(
                scene_id=scene.id,
                material_id=ma.id,
                org_node_id=a.id,
                department_name=a.name,
                matter_title="战备值班",
                duty_text="组织战备值班",
                role="主办",
                source_ref="a.docx#1",
            ),
            DutyItem(
                scene_id=scene.id,
                material_id=mb.id,
                org_node_id=b.id,
                department_name=b.name,
                matter_title="被装保障",
                duty_text="负责被装保障",
                role="主办",
                source_ref="b.docx#1",
            ),
        ]
    )
    review = AuditReview(
        scene_id=scene.id,
        name="覆盖联审",
        material_ids=[ma.id, mb.id],
        status="ready",
    )
    session.add(review)
    session.flush()
    return review


def test_coverage_rule_adds_omission_when_enabled(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory
    from orchestrator.pipeline import AuditPipeline

    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'c1.db').as_posix()}")
    with SessionLocal() as session:
        review = _two_dept_review(session, with_coverage=True)
        findings = AuditPipeline(session, RULE_PACK).run_review(review.id)
        session.commit()
        cov = [f for f in findings if f.source_kind == "coverage_rule"]
        assert cov, "应检出覆盖类遗漏"
        assert all(f.category == "omission" for f in cov)
        assert review.coverage_enabled is True


def test_without_coverage_still_runs_and_no_coverage_findings(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory
    from orchestrator.pipeline import AuditPipeline

    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'c2.db').as_posix()}")
    with SessionLocal() as session:
        review = _two_dept_review(session, with_coverage=False)
        findings = AuditPipeline(session, RULE_PACK).run_review(review.id)
        session.commit()
        assert review.coverage_enabled is False
        assert not any(f.source_kind == "coverage_rule" for f in findings)
        assert "coverage_check" in (review.skipped_stages or [])


def test_kb_evidence_does_not_change_category(tmp_path, monkeypatch):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    monkeypatch.setenv("DUTY_KB_EVIDENCE", "1")
    from common.models import make_session_factory
    from orchestrator.pipeline import AuditPipeline

    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 'c3.db').as_posix()}")
    with SessionLocal() as session:
        review = _two_dept_review(session, with_coverage=True)
        pipe = AuditPipeline(session, RULE_PACK, knowledge_store=_FakeKb())
        findings = pipe.run_review(review.id)
        session.commit()
        # 有知识命中时 evidence 可含 knowledge_hits，但 category 仍是结构/覆盖结论
        assert any(f.category == "omission" for f in findings)
        for f in findings:
            if any(
                isinstance(e, dict) and "knowledge_hits" in e for e in (f.evidence or [])
            ):
                assert f.category in {"omission", "overlap", "vague", "broken_handoff", "conflict", "suspended", "hard_to_assign"}
                assert "kb" in (f.channels or [])
