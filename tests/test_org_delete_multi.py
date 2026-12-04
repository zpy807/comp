# -*- coding: utf-8 -*-
"""多组织删除：必须删掉点中的那一套，且另一套不受影响。"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db = tmp_path / "multi_del.db"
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


def test_delete_specific_org_keeps_other(client):
    h = {"Authorization": "Bearer admin"}
    a = client.post("/api/scenes", json={"code": "org-a", "name": "甲组织"}, headers=h)
    b = client.post("/api/scenes", json={"code": "org-b", "name": "乙组织"}, headers=h)
    assert a.status_code == 200, a.text
    assert b.status_code == 200, b.text

    ra = client.post(
        "/api/scenes/org-a/org-nodes",
        json={"code": "a-root", "name": "甲根", "level_type": "root"},
        headers=h,
    )
    rb = client.post(
        "/api/scenes/org-b/org-nodes",
        json={"code": "b-root", "name": "乙根", "level_type": "root"},
        headers=h,
    )
    assert ra.status_code == 200, ra.text
    assert rb.status_code == 200, rb.text
    dept_a = client.post(
        "/api/scenes/org-a/org-nodes",
        json={
            "code": "a-dept",
            "name": "甲部门",
            "level_type": "department",
            "parent_id": ra.json()["id"],
        },
        headers=h,
    ).json()
    rule = client.post(
        "/api/scenes/org-a/rules",
        json={
            "name": "甲覆盖",
            "check_type": "coverage",
            "owner_dept_id": dept_a["id"],
            "scope_level": "department",
            "scope_dept_ids": [dept_a["id"]],
            "enabled": True,
            "definition": {
                "intent": "测",
                "applies_when": ["测"],
                "decide": "测",
                "evidence_need": "原文",
                "look_for": ["主责"],
                "detectors": {"coverage_matters": ["事项"]},
            },
        },
        headers=h,
    )
    assert rule.status_code == 200, rule.text

    wiped = client.delete("/api/scenes/org-a", headers=h)
    assert wiped.status_code == 200, wiped.text
    body = wiped.json()
    assert body.get("scene_code") == "org-a"
    assert body.get("scene_name") == "甲组织"

    listed = client.get("/api/scenes", headers=h).json()
    codes = {s["code"] for s in listed}
    assert "org-a" not in codes
    assert "org-b" in codes

    tree_b = client.get("/api/scenes/org-b/org-tree", headers=h)
    assert tree_b.status_code == 200
    assert tree_b.json()[0]["name"] == "乙根"


def test_delete_by_id_and_blank_code_repair(client, tmp_path, monkeypatch):
    """空编码组织：列表会补编码；删除必须按 id 删对目标。"""
    h = {"Authorization": "Bearer admin"}
    keep = client.post("/api/scenes", json={"code": "keep-me", "name": "保留组织"}, headers=h)
    assert keep.status_code == 200, keep.text

    # 直接往库里塞一条空编码，模拟历史脏数据
    import os
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    db_url = os.environ["DUTY_DB_URL"]
    eng = create_engine(db_url)
    Session = sessionmaker(bind=eng)
    from common.models import OrgScene

    with Session() as session:
        blank = OrgScene(code="", name="空编码组织", framework_mounted=False)
        session.add(blank)
        session.commit()
        blank_id = blank.id

    listed = client.get("/api/scenes", headers=h)
    assert listed.status_code == 200, listed.text
    rows = listed.json()
    blank_row = next(s for s in rows if s["id"] == blank_id)
    assert blank_row["code"], "列表应补上非空编码"
    assert any(s["code"] == "keep-me" for s in rows)

    wiped = client.delete(f"/api/scenes/id/{blank_id}", headers=h)
    assert wiped.status_code == 200, wiped.text
    assert wiped.json().get("scene_id") == blank_id

    after = {s["id"] for s in client.get("/api/scenes", headers=h).json()}
    assert blank_id not in after
    assert keep.json()["id"] in after
