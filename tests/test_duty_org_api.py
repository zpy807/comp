"""P1/P2：组织树与规则 HTTP 接口。"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db = tmp_path / "duty_api.db"
    monkeypatch.setenv("DUTY_DB_URL", f"sqlite:///{db.as_posix()}")
    monkeypatch.setenv("DUTY_LLM_ENABLED", "0")
    import importlib
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    sys.path.insert(0, str(ROOT))
    for mod in ("apps.api.main", "apps.api.duty_routes"):
        if mod in sys.modules:
            del sys.modules[mod]
    import apps.api.main as main_mod

    importlib.reload(main_mod)
    from fastapi.testclient import TestClient

    return TestClient(main_mod.app)


def test_org_tree_create_and_list(client):
    r = client.post(
        "/api/scenes",
        json={"code": "army-api", "name": "API军区", "framework_mounted": False},
        headers={"Authorization": "Bearer admin"},
    )
    assert r.status_code == 200, r.text
    root = client.post(
        "/api/scenes/army-api/org-nodes",
        json={"code": "root", "name": "API军区", "level_type": "root"},
        headers={"Authorization": "Bearer admin"},
    )
    assert root.status_code == 200, root.text
    root_id = root.json()["id"]
    dept = client.post(
        "/api/scenes/army-api/org-nodes",
        json={
            "code": "staff",
            "name": "参谋部",
            "level_type": "department",
            "parent_id": root_id,
        },
        headers={"Authorization": "Bearer admin"},
    )
    assert dept.status_code == 200, dept.text
    tree = client.get(
        "/api/scenes/army-api/org-tree",
        headers={"Authorization": "Bearer admin"},
    )
    assert tree.status_code == 200
    body = tree.json()
    assert body[0]["name"] == "API军区"
    assert body[0]["children"][0]["name"] == "参谋部"


def test_scenes_isolated_in_org_tree(client):
    client.post(
        "/api/scenes",
        json={"code": "a1", "name": "A", "framework_mounted": False},
        headers={"Authorization": "Bearer admin"},
    )
    client.post(
        "/api/scenes",
        json={"code": "b1", "name": "B", "framework_mounted": False},
        headers={"Authorization": "Bearer admin"},
    )
    client.post(
        "/api/scenes/a1/org-nodes",
        json={"code": "r", "name": "A根", "level_type": "root"},
        headers={"Authorization": "Bearer admin"},
    )
    client.post(
        "/api/scenes/b1/org-nodes",
        json={"code": "r", "name": "B根", "level_type": "root"},
        headers={"Authorization": "Bearer admin"},
    )
    ta = client.get("/api/scenes/a1/org-tree", headers={"Authorization": "Bearer admin"}).json()
    tb = client.get("/api/scenes/b1/org-tree", headers={"Authorization": "Bearer admin"}).json()
    assert ta[0]["name"] == "A根"
    assert tb[0]["name"] == "B根"


def test_rule_enable_without_scope_returns_422(client):
    headers = {"Authorization": "Bearer admin"}
    client.post(
        "/api/scenes",
        json={"code": "rule-s", "name": "规则场景", "framework_mounted": False},
        headers=headers,
    )
    root = client.post(
        "/api/scenes/rule-s/org-nodes",
        json={"code": "r", "name": "规则根", "level_type": "root"},
        headers=headers,
    ).json()
    bad = client.post(
        "/api/scenes/rule-s/rules",
        json={
            "rule_key": "vague.x",
            "check_type": "vague",
            "scope_level": "department",
            "scope_dept_ids": [],
            "scope_all_in_level": False,
            "enabled": True,
            "definition": {},
        },
        headers=headers,
    )
    assert bad.status_code == 422
    ok = client.post(
        "/api/scenes/rule-s/rules",
        json={
            "rule_key": "vague.star",
            "check_type": "vague",
            "scope_level": "*",
            "enabled": True,
            "owner_dept_id": root["id"],
            "definition": {"vague_patterns": ["有关"]},
        },
        headers=headers,
    )
    assert ok.status_code == 200, ok.text
    listed = client.get(
        "/api/scenes/rule-s/rules",
        headers=headers,
    )
    assert listed.status_code == 200
    assert any(x["rule_key"] == "vague.star" for x in listed.json())


def test_import_org_builds_tree(client):
    csv_path = ROOT / "docs" / "samples" / "army-military-region" / "org" / "organization-directory.csv"
    client.post(
        "/api/scenes",
        json={"code": "army-military-region", "name": "示例·某陆军军区", "framework_mounted": False},
        headers={"Authorization": "Bearer admin"},
    )
    imp = client.post(
        f"/api/scenes/army-military-region/import-org?path={csv_path.as_posix()}",
        headers={"Authorization": "Bearer admin"},
    )
    assert imp.status_code == 200, imp.text
    tree = client.get(
        "/api/scenes/army-military-region/org-tree",
        headers={"Authorization": "Bearer admin"},
    )
    assert tree.status_code == 200
    children = tree.json()[0]["children"]
    names = {c["name"] for c in children}
    assert "参谋部" in names


def test_import_org_file_and_outline_and_update(client):
    headers = {"Authorization": "Bearer admin"}
    client.post(
        "/api/scenes",
        json={"code": "univ-demo", "name": "示例大学", "framework_mounted": False},
        headers=headers,
    )
    csv_body = "编码,名称,类型,隶属,职能概要\nJW,教务处,部门,示例大学,教学安排\n"
    up = client.post(
        "/api/scenes/univ-demo/import-org-file",
        headers=headers,
        files={"file": ("org.csv", csv_body.encode("utf-8"), "text/csv")},
    )
    assert up.status_code == 200, up.text
    assert up.json()["imported"] >= 1

    outline = "示例大学\n  教务处\n    注册中心\n  研究生院\n"
    ot = client.post(
        "/api/scenes/univ-demo/org-outline",
        headers=headers,
        json={"text": outline, "replace": False},
    )
    assert ot.status_code == 200, ot.text
    tree = client.get("/api/scenes/univ-demo/org-tree", headers=headers).json()
    root = tree[0]
    assert root["name"] == "示例大学"
    dept_names = {c["name"] for c in root["children"]}
    assert "教务处" in dept_names
    assert "研究生院" in dept_names
    jw = next(c for c in root["children"] if c["name"] == "教务处")
    assert any(c["name"] == "注册中心" for c in jw["children"])

    patched = client.patch(
        f"/api/org-nodes/{jw['id']}",
        headers=headers,
        json={"name": "教务部", "level_type": "department"},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["name"] == "教务部"

    disabled = client.post(f"/api/org-nodes/{jw['children'][0]['id']}/disable", headers=headers)
    assert disabled.status_code == 200, disabled.text
    enabled = client.post(f"/api/org-nodes/{jw['children'][0]['id']}/enable", headers=headers)
    assert enabled.status_code == 200, enabled.text


def test_delete_org_node_cascades_materials_and_kb(client, tmp_path):
    headers = {"Authorization": "Bearer admin"}
    client.post(
        "/api/scenes",
        json={"code": "del-org", "name": "删除测", "framework_mounted": False},
        headers=headers,
    )
    root = client.post(
        "/api/scenes/del-org/org-nodes",
        json={"code": "r", "name": "根", "level_type": "root"},
        headers=headers,
    ).json()
    dept = client.post(
        "/api/scenes/del-org/org-nodes",
        json={
            "code": "staff",
            "name": "参谋部",
            "level_type": "department",
            "parent_id": root["id"],
        },
        headers=headers,
    ).json()
    office = client.post(
        "/api/scenes/del-org/org-nodes",
        json={
            "code": "ops",
            "name": "作战处",
            "level_type": "office",
            "parent_id": dept["id"],
        },
        headers=headers,
    ).json()

    import os
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import Material, OrgScene, make_session_factory
    from common.platform_models import KbChunk, KbDocument, KnowledgeBase

    (tmp_path / "staff.docx").write_bytes(b"x")
    (tmp_path / "kb-staff.docx").write_bytes(b"y")
    factory = make_session_factory(os.environ["DUTY_DB_URL"])
    with factory() as session:
        scene = session.query(OrgScene).filter_by(code="del-org").one()
        session.add(
            Material(
                scene_id=scene.id,
                org_node_id=dept["id"],
                org_path="根/参谋部",
                level_type="department",
                filename="staff.docx",
                storage_path=str(tmp_path / "staff.docx"),
                status="parsed",
                department_name="参谋部",
            )
        )
        kb = KnowledgeBase(code="del-org-kb", name="测库", scene_id=scene.id)
        session.add(kb)
        session.flush()
        doc = KbDocument(
            kb_id=kb.id,
            title="参谋材料",
            filename="staff.docx",
            storage_path=str(tmp_path / "kb-staff.docx"),
            tags=[f"org_node:{dept['id']}"],
            status="indexed",
        )
        session.add(doc)
        session.flush()
        session.add(KbChunk(kb_id=kb.id, document_id=doc.id, ordinal=0, content="片段"))
        session.commit()

    deleted = client.delete(
        f"/api/org-nodes/{dept['id']}?allow_with_children=true", headers=headers
    )
    assert deleted.status_code == 200, deleted.text
    body = deleted.json()
    assert dept["id"] in body["deleted_node_ids"]
    assert office["id"] in body["deleted_node_ids"]
    assert body["deleted_materials"] >= 1
    assert body["deleted_kb_documents"] >= 1

    tree = client.get("/api/scenes/del-org/org-tree", headers=headers).json()
    assert tree[0]["name"] == "根"
    assert tree[0]["children"] == []


def test_delete_scene_removes_kb(client, tmp_path):
    headers = {"Authorization": "Bearer admin"}
    client.post(
        "/api/scenes",
        json={"code": "wipe-s", "name": "整套删", "framework_mounted": False},
        headers=headers,
    )
    root = client.post(
        "/api/scenes/wipe-s/org-nodes",
        json={"code": "r", "name": "根", "level_type": "root"},
        headers=headers,
    ).json()

    import os
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import OrgScene, make_session_factory
    from common.platform_models import KbDocument, KnowledgeBase

    factory = make_session_factory(os.environ["DUTY_DB_URL"])
    with factory() as session:
        scene = session.query(OrgScene).filter_by(code="wipe-s").one()
        kb = KnowledgeBase(code="wipe-kb", name="整套库", scene_id=scene.id)
        session.add(kb)
        session.flush()
        session.add(
            KbDocument(
                kb_id=kb.id,
                title="制度",
                filename="rule.txt",
                storage_path=str(tmp_path / "rule.txt"),
                status="uploaded",
            )
        )
        (tmp_path / "rule.txt").write_bytes(b"z")
        session.commit()

    wiped = client.delete("/api/scenes/wipe-s", headers=headers)
    assert wiped.status_code == 200, wiped.text
    assert root["id"] in wiped.json()["deleted_node_ids"]
    assert wiped.json()["deleted_kb_documents"] >= 1

    listed = client.get("/api/scenes", headers=headers).json()
    assert all(s["code"] != "wipe-s" for s in listed)


def test_delete_scene_wipes_all_related_rows(client, tmp_path):
    """删除组织后，审核、问题、规则、材料、职责条目、知识库等必须一并清空。"""
    headers = {"Authorization": "Bearer admin"}
    client.post(
        "/api/scenes",
        json={"code": "full-wipe", "name": "全量清空", "framework_mounted": False},
        headers=headers,
    )
    root = client.post(
        "/api/scenes/full-wipe/org-nodes",
        json={"code": "r", "name": "根", "level_type": "root"},
        headers=headers,
    ).json()
    dept = client.post(
        "/api/scenes/full-wipe/org-nodes",
        json={
            "code": "d1",
            "name": "教育局",
            "level_type": "department",
            "parent_id": root["id"],
        },
        headers=headers,
    ).json()

    import os
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import (
        AuditEvent,
        AuditReview,
        DutyItem,
        FeedbackEvent,
        Finding,
        Material,
        OrgNode,
        OrgScene,
        ReviewRule,
        RuleSuggestion,
        WorkTopic,
        make_session_factory,
    )
    from common.platform_models import KbDocument, KnowledgeBase

    factory = make_session_factory(os.environ["DUTY_DB_URL"])
    with factory() as session:
        scene = session.query(OrgScene).filter_by(code="full-wipe").one()
        mat = Material(
            scene_id=scene.id,
            org_node_id=dept["id"],
            department_name="教育局",
            filename="a.docx",
            storage_path=str(tmp_path / "a.docx"),
            status="parsed",
        )
        (tmp_path / "a.docx").write_bytes(b"x")
        session.add(mat)
        session.flush()
        session.add(
            DutyItem(
                scene_id=scene.id,
                material_id=mat.id,
                org_node_id=dept["id"],
                department_name="教育局",
                matter_title="办学",
                duty_text="负责有关工作",
                role="主责",
            )
        )
        review = AuditReview(
            scene_id=scene.id,
            name="联审1",
            material_ids=[mat.id],
            status="done",
        )
        session.add(review)
        session.flush()
        session.add(
            Finding(
                audit_review_id=review.id,
                finding_key="f1",
                category="vague",
                matter="办学",
                summary="空话",
                departments=["教育局"],
                org_node_ids=[dept["id"]],
            )
        )
        session.add(
            AuditEvent(audit_review_id=review.id, actor="admin", action="run", detail={})
        )
        session.add(
            FeedbackEvent(
                scene_id=scene.id,
                audit_review_id=review.id,
                action="accept",
                actor="admin",
            )
        )
        session.add(
            ReviewRule(
                scene_id=scene.id,
                rule_key="k1",
                version="v1",
                name="规则1",
                check_type="vague",
                owner_dept_id=dept["id"],
                scope_level="department",
                scope_dept_ids=[dept["id"]],
                definition={"intent": "盯空话", "decide": "命中"},
                enabled=True,
                source="manual",
            )
        )
        session.add(
            RuleSuggestion(
                scene_id=scene.id,
                source="power_list",
                check_type="coverage",
                status="pending",
                proposed_scope_level="department",
                proposed_scope_dept_ids=[dept["id"]],
                proposed_owner_dept_id=dept["id"],
                definition={"intent": "覆盖", "decide": "无人主责"},
            )
        )
        session.add(WorkTopic(scene_id=scene.id, title="主题A", enabled=True))
        kb = KnowledgeBase(code="full-wipe-kb", name="库", scene_id=scene.id)
        session.add(kb)
        session.flush()
        session.add(
            KbDocument(
                kb_id=kb.id,
                title="制度",
                filename="b.txt",
                storage_path=str(tmp_path / "b.txt"),
                status="uploaded",
            )
        )
        (tmp_path / "b.txt").write_bytes(b"y")
        session.commit()
        scene_id = scene.id
        review_id = review.id

    body = client.delete(f"/api/scenes/id/{scene_id}", headers=headers)
    assert body.status_code == 200, body.text
    data = body.json()
    assert data["deleted_reviews"] >= 1
    assert data["deleted_rules"] >= 1
    assert data["deleted_suggestions"] >= 1
    assert data["deleted_materials"] >= 1
    assert data["deleted_findings"] >= 1
    assert data["deleted_kb_documents"] >= 1

    with factory() as session:
        assert session.query(OrgScene).filter_by(id=scene_id).one_or_none() is None
        assert session.query(OrgNode).filter_by(scene_id=scene_id).count() == 0
        assert session.query(Material).filter_by(scene_id=scene_id).count() == 0
        assert session.query(DutyItem).filter_by(scene_id=scene_id).count() == 0
        assert session.query(AuditReview).filter_by(scene_id=scene_id).count() == 0
        assert session.query(ReviewRule).filter_by(scene_id=scene_id).count() == 0
        assert session.query(RuleSuggestion).filter_by(scene_id=scene_id).count() == 0
        assert session.query(FeedbackEvent).filter_by(scene_id=scene_id).count() == 0
        assert session.query(WorkTopic).filter_by(scene_id=scene_id).count() == 0
        assert session.query(KnowledgeBase).filter_by(scene_id=scene_id).count() == 0
        assert session.query(Finding).filter_by(audit_review_id=review_id).count() == 0
        assert session.query(AuditEvent).filter_by(audit_review_id=review_id).count() == 0
