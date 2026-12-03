"""P9：工作主题缺口。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_topic_gap_without_rule_and_covered_with_rule(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory
    from duty_engine.work_topics import list_gaps, upsert_work_topic
    from org.service import OrgService, upsert_review_rule

    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 't.db').as_posix()}")
    with SessionLocal() as session:
        org = OrgService(session)
        scene = org.ensure_scene("t1", "主题场景")
        root = org.create_node(scene.code, code="r", name="根", level_type="root")
        upsert_work_topic(session, scene_id=scene.id, title="营区消防设施维护与演练组织")
        gaps = list_gaps(session, scene.id)
        assert any(g.title.startswith("营区消防") and g.status == "gap" for g in gaps)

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
        gaps2 = list_gaps(session, scene.id)
        assert not any(g.title.startswith("营区消防") for g in gaps2)
        session.commit()


def test_no_topics_does_not_block(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory
    from duty_engine.work_topics import list_gaps
    from org.service import OrgService

    SessionLocal = make_session_factory(f"sqlite:///{(tmp_path / 't2.db').as_posix()}")
    with SessionLocal() as session:
        scene = OrgService(session).ensure_scene("t2", "空主题")
        assert list_gaps(session, scene.id) == []
