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
    client.post(
        "/api/scenes",
        json={"code": "rule-s", "name": "规则场景", "framework_mounted": False},
        headers={"Authorization": "Bearer admin"},
    )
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
        headers={"Authorization": "Bearer admin"},
    )
    assert bad.status_code == 422
    ok = client.post(
        "/api/scenes/rule-s/rules",
        json={
            "rule_key": "vague.star",
            "check_type": "vague",
            "scope_level": "*",
            "enabled": True,
            "definition": {"vague_patterns": ["有关"]},
        },
        headers={"Authorization": "Bearer admin"},
    )
    assert ok.status_code == 200, ok.text
    listed = client.get(
        "/api/scenes/rule-s/rules",
        headers={"Authorization": "Bearer admin"},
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
