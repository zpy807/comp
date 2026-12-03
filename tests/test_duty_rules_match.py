"""P0/P2：规则归属校验与按材料匹配。"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def session_factory(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory

    db = tmp_path / "rules.db"
    return make_session_factory(f"sqlite:///{db.as_posix()}")


def _scene_with_depts(session):
    from org.service import OrgService, upsert_review_rule

    org = OrgService(session)
    scene = org.ensure_scene("s1", "场景一")
    root = org.create_node(scene.code, code="root", name="根", level_type="root")
    staff = org.create_node(
        scene.code, code="staff", name="参谋部", level_type="department", parent_id=root.id
    )
    logistics = org.create_node(
        scene.code,
        code="log",
        name="后勤保障部",
        level_type="department",
        parent_id=root.id,
    )
    return org, scene, root, staff, logistics, upsert_review_rule


def test_cannot_enable_rule_without_scope(session_factory):
    from common.models import validate_review_rule_scope

    with pytest.raises(ValueError, match="归属部门"):
        validate_review_rule_scope(
            scope_level="*",
            scope_dept_ids=[],
            scope_all_in_level=False,
            enabled=True,
            owner_dept_id=None,
        )
    with pytest.raises(ValueError, match="适用层级"):
        validate_review_rule_scope(
            scope_level="",
            scope_dept_ids=[],
            scope_all_in_level=False,
            enabled=True,
            owner_dept_id=1,
        )
    with pytest.raises(ValueError, match="部门"):
        validate_review_rule_scope(
            scope_level="department",
            scope_dept_ids=[],
            scope_all_in_level=False,
            enabled=True,
            owner_dept_id=1,
        )
    validate_review_rule_scope(
        scope_level="*",
        scope_dept_ids=[],
        scope_all_in_level=False,
        enabled=True,
        owner_dept_id=1,
    )


def test_load_rules_for_material_respects_dept_scope(session_factory):
    from org.service import load_rules_for_material

    with session_factory() as session:
        org, scene, root, staff, logistics, upsert = _scene_with_depts(session)
        upsert(
            session,
            scene_id=scene.id,
            rule_key="vague.staff",
            version="v1",
            name="参谋部空话",
            check_type="vague",
            scope_level="department",
            scope_dept_ids=[staff.id],
            scope_all_in_level=False,
            definition={"vague_patterns": ["配合做好有关"]},
            enabled=True,
            owner_dept_id=staff.id,
        )
        upsert(
            session,
            scene_id=scene.id,
            rule_key="vague.star",
            version="v1",
            name="全树空话",
            check_type="vague",
            scope_level="*",
            scope_dept_ids=[],
            scope_all_in_level=False,
            definition={"vague_patterns": ["有关工作"]},
            enabled=True,
            owner_dept_id=root.id,
        )
        session.commit()

        for_staff = load_rules_for_material(
            session,
            scene_id=scene.id,
            org_node_id=staff.id,
            level_type="department",
        )
        keys_staff = {r.rule_key for r in for_staff}
        assert keys_staff == {"vague.staff", "vague.star"}

        for_log = load_rules_for_material(
            session,
            scene_id=scene.id,
            org_node_id=logistics.id,
            level_type="department",
        )
        keys_log = {r.rule_key for r in for_log}
        assert keys_log == {"vague.star"}
        assert "vague.staff" not in keys_log


def test_scope_all_in_level_matches_same_level(session_factory):
    from org.service import load_rules_for_material

    with session_factory() as session:
        _, scene, root, staff, logistics, upsert = _scene_with_depts(session)
        upsert(
            session,
            scene_id=scene.id,
            rule_key="overlap.dept",
            version="v1",
            name="部门层重叠",
            check_type="overlap",
            scope_level="department",
            scope_dept_ids=[],
            scope_all_in_level=True,
            definition={},
            enabled=True,
            owner_dept_id=root.id,
        )
        session.commit()
        for_staff = load_rules_for_material(
            session, scene_id=scene.id, org_node_id=staff.id, level_type="department"
        )
        for_log = load_rules_for_material(
            session, scene_id=scene.id, org_node_id=logistics.id, level_type="department"
        )
        assert any(r.rule_key == "overlap.dept" for r in for_staff)
        assert any(r.rule_key == "overlap.dept" for r in for_log)
        for_root_level = load_rules_for_material(
            session, scene_id=scene.id, org_node_id=staff.id, level_type="root"
        )
        # level 不匹配且未显式列入 dept 时不应命中 all_in_level
        assert not any(r.rule_key == "overlap.dept" for r in for_root_level)


def test_child_rule_overrides_parent_same_key(session_factory):
    from org.service import load_rules_for_material

    with session_factory() as session:
        _, scene, root, staff, logistics, upsert = _scene_with_depts(session)
        parent = upsert(
            session,
            scene_id=scene.id,
            rule_key="vague.generic",
            version="v1",
            name="上级空话",
            check_type="vague",
            scope_level="*",
            scope_dept_ids=[],
            scope_all_in_level=False,
            definition={"intent": "parent"},
            enabled=True,
            owner_dept_id=root.id,
        )
        child = upsert(
            session,
            scene_id=scene.id,
            rule_key="vague.generic",
            version="v1",
            name="下级空话",
            check_type="vague",
            scope_level="department",
            scope_dept_ids=[staff.id],
            scope_all_in_level=False,
            definition={"intent": "child"},
            enabled=True,
            owner_dept_id=staff.id,
        )
        session.commit()
        for_staff = load_rules_for_material(
            session, scene_id=scene.id, org_node_id=staff.id, level_type="department"
        )
        keyed = {r.rule_key: r for r in for_staff}
        assert keyed["vague.generic"].id == child.id
        for_log = load_rules_for_material(
            session, scene_id=scene.id, org_node_id=logistics.id, level_type="department"
        )
        keyed_log = {r.rule_key: r for r in for_log}
        assert keyed_log["vague.generic"].id == parent.id
