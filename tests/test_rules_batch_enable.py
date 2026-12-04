# -*- coding: utf-8 -*-
"""按部门批量启停正式规则。"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def session_factory(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory

    return make_session_factory(f"sqlite:///{(tmp_path / 'batch.db').as_posix()}")


def test_batch_enable_by_department(session_factory):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import ReviewRule
    from org.service import (
        OrgService,
        batch_set_rules_enabled_by_dept,
        upsert_review_rule,
    )

    with session_factory() as session:
        org = OrgService(session)
        scene = org.ensure_scene("batch-en", "批量启停")
        root = org.create_node(scene.code, code="root", name="根", level_type="root")
        dept_a = org.create_node(
            scene.code,
            code="a",
            name="甲部门",
            level_type="department",
            parent_id=root.id,
        )
        office = org.create_node(
            scene.code,
            code="a-off",
            name="甲处室",
            level_type="office",
            parent_id=dept_a.id,
        )
        dept_b = org.create_node(
            scene.code,
            code="b",
            name="乙部门",
            level_type="department",
            parent_id=root.id,
        )

        def mk(key, owner_id, enabled=False):
            return upsert_review_rule(
                session,
                scene_id=scene.id,
                rule_key=key,
                version="v1",
                name=key,
                check_type="coverage",
                scope_level="department",
                scope_dept_ids=[owner_id],
                scope_all_in_level=False,
                definition={
                    "intent": "测",
                    "applies_when": ["测"],
                    "decide": "测",
                    "evidence_need": "原文",
                    "look_for": ["主责"],
                    "detectors": {"coverage_matters": ["事项甲"]},
                },
                enabled=enabled,
                owner_dept_id=owner_id,
            )

        r1 = mk("cov.a1", dept_a.id, enabled=False)
        r2 = mk("cov.a2", dept_a.id, enabled=False)
        r3 = mk("cov.office", office.id, enabled=False)
        r4 = mk("cov.b", dept_b.id, enabled=False)
        session.commit()

        # 仅部门本级
        out = batch_set_rules_enabled_by_dept(
            session,
            scene_id=scene.id,
            owner_dept_id=dept_a.id,
            enabled=True,
            include_descendants=False,
        )
        session.commit()
        assert out["changed"] == 2
        assert session.get(ReviewRule, r1.id).enabled is True
        assert session.get(ReviewRule, r2.id).enabled is True
        assert session.get(ReviewRule, r3.id).enabled is False
        assert session.get(ReviewRule, r4.id).enabled is False

        # 含下级处室
        out2 = batch_set_rules_enabled_by_dept(
            session,
            scene_id=scene.id,
            owner_dept_id=dept_a.id,
            enabled=True,
            include_descendants=True,
        )
        session.commit()
        assert out2["changed"] == 1
        assert session.get(ReviewRule, r3.id).enabled is True

        # 批量失效
        out3 = batch_set_rules_enabled_by_dept(
            session,
            scene_id=scene.id,
            owner_dept_id=dept_a.id,
            enabled=False,
            include_descendants=True,
        )
        session.commit()
        assert out3["changed"] == 3
        assert session.get(ReviewRule, r1.id).enabled is False
        assert session.get(ReviewRule, r4.id).enabled is False
