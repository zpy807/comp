"""P0/P1：组织树并行模型与基础行为。"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_CSV = ROOT / "docs" / "samples" / "army-military-region" / "org" / "organization-directory.csv"


@pytest.fixture()
def session_factory(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory

    db = tmp_path / "org_tree.db"
    return make_session_factory(f"sqlite:///{db.as_posix()}")


def test_create_tree_and_get_nested(session_factory):
    from org.service import OrgService

    with session_factory() as session:
        org = OrgService(session)
        scene = org.ensure_scene("army-test", "示例军区")
        root = org.create_node(
            scene.code, code="root", name="示例军区", level_type="root", parent_id=None
        )
        staff = org.create_node(
            scene.code,
            code="staff",
            name="参谋部",
            level_type="department",
            parent_id=root.id,
        )
        org.create_node(
            scene.code,
            code="ops",
            name="作战处",
            level_type="office",
            parent_id=staff.id,
        )
        session.commit()

        tree = org.get_org_tree(scene.code)
        assert len(tree) == 1
        assert tree[0]["name"] == "示例军区"
        assert tree[0]["children"][0]["name"] == "参谋部"
        assert tree[0]["children"][0]["children"][0]["name"] == "作战处"
        assert "参谋部" in tree[0]["children"][0]["path"]


def test_sibling_name_unique_and_disable_guards(session_factory):
    from org.service import OrgService

    with session_factory() as session:
        org = OrgService(session)
        scene = org.ensure_scene("u1", "大学A")
        root = org.create_node(scene.code, code="r", name="大学A", level_type="root")
        org.create_node(
            scene.code, code="a", name="教务处", level_type="department", parent_id=root.id
        )
        with pytest.raises(ValueError, match="同名"):
            org.create_node(
                scene.code,
                code="b",
                name="教务处",
                level_type="department",
                parent_id=root.id,
            )
        child = org.create_node(
            scene.code, code="c", name="研究生院", level_type="department", parent_id=root.id
        )
        with pytest.raises(ValueError, match="根节点"):
            org.disable_node(root.id)
        org.disable_node(child.id)
        assert child.enabled is False
        session.commit()


def test_two_scenes_do_not_share_nodes(session_factory):
    from org.service import OrgService

    with session_factory() as session:
        org = OrgService(session)
        a = org.ensure_scene("army", "陆军")
        b = org.ensure_scene("univ", "大学")
        org.create_node(a.code, code="r", name="陆军根", level_type="root")
        org.create_node(b.code, code="r", name="大学根", level_type="root")
        session.commit()
        ta = org.get_org_tree("army")
        tb = org.get_org_tree("univ")
        assert ta[0]["name"] == "陆军根"
        assert tb[0]["name"] == "大学根"
        assert ta[0]["id"] != tb[0]["id"]


def test_csv_import_also_builds_org_nodes(session_factory):
    from common.models import OrgNode
    from org.service import OrgService

    with session_factory() as session:
        org = OrgService(session)
        scene = org.ensure_scene("army-military-region", "示例·某陆军军区")
        n = org.import_directory_csv(scene, SAMPLE_CSV)
        session.commit()
        assert n >= 7
        nodes = session.query(OrgNode).filter_by(scene_id=scene.id).all()
        assert any(x.level_type == "root" for x in nodes)
        assert any(x.name == "参谋部" for x in nodes)
        tree = org.get_org_tree(scene.code)
        assert tree[0]["level_type"] == "root"
        names = {c["name"] for c in tree[0]["children"]}
        assert "参谋部" in names


def test_outline_import_builds_nested_tree(session_factory):
    from org.service import OrgService

    with session_factory() as session:
        org = OrgService(session)
        scene = org.ensure_scene("outline-s", "大纲场景")
        n = org.import_outline_text(
            scene,
            "大纲场景\n  甲部门\n    一处\n  乙部门\n",
            replace=False,
        )
        session.commit()
        assert n >= 3
        tree = org.get_org_tree(scene.code)
        assert tree[0]["children"][0]["name"] == "甲部门"
        assert tree[0]["children"][0]["children"][0]["name"] == "一处"
        org.update_node(tree[0]["children"][0]["id"], name="甲部")
        session.commit()
        tree2 = org.get_org_tree(scene.code)
        assert tree2[0]["children"][0]["name"] == "甲部"
        assert "甲部" in tree2[0]["children"][0]["children"][0]["path"]
