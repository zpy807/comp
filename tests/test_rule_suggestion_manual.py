# -*- coding: utf-8 -*-
"""手工维护待审规则：新建完整字段、仅允许删除 pending。"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db = tmp_path / "manual_sug.db"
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


def _seed_scene(client):
    h = {"Authorization": "Bearer admin"}
    assert client.post(
        "/api/scenes",
        json={"code": "manual-sc", "name": "手工场景"},
        headers=h,
    ).status_code == 200
    root = client.post(
        "/api/scenes/manual-sc/org-nodes",
        json={"code": "root", "name": "根", "level_type": "root"},
        headers=h,
    ).json()
    dept = client.post(
        "/api/scenes/manual-sc/org-nodes",
        json={
            "code": "staff",
            "name": "参谋部",
            "level_type": "department",
            "parent_id": root["id"],
        },
        headers=h,
    ).json()
    return h, dept["id"]


def test_create_and_delete_pending_manual_suggestion(client):
    h, dept_id = _seed_scene(client)
    created = client.post(
        "/api/scenes/manual-sc/rule-suggestions",
        json={
            "name": "职责表述模糊",
            "check_type": "vague",
            "owner_dept_id": dept_id,
            "intent": "盯空话",
            "decide": "出现有关/相关且无主责则命中",
            "look_for": ["有关", "相关"],
            "pass_example": "参谋部主办训练计划",
            "fail_example": "各部门配合做好有关工作",
            "evidence_need": "引用原文",
            "source_ref": "制度§2.1",
        },
        headers=h,
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["status"] == "pending"
    assert body["source"] == "manual"
    assert body["check_type"] == "vague"
    assert body["proposed_owner_dept_id"] == dept_id
    sug_id = body["id"]

    wiped = client.delete(f"/api/rule-suggestions/{sug_id}", headers=h)
    assert wiped.status_code == 200, wiped.text
    assert wiped.json()["deleted"] is True

    listed = client.get(
        "/api/scenes/manual-sc/rule-suggestions?status=pending",
        headers=h,
    ).json()
    assert all(s["id"] != sug_id for s in listed)


def test_cannot_delete_non_pending_suggestion(client):
    h, dept_id = _seed_scene(client)
    created = client.post(
        "/api/scenes/manual-sc/rule-suggestions",
        json={
            "name": "待接受",
            "check_type": "overlap",
            "owner_dept_id": dept_id,
            "intent": "双主责",
            "decide": "两家主责则命中",
            "source_ref": "人工",
        },
        headers=h,
    ).json()
    sug_id = created["id"]
    accepted = client.post(
        f"/api/rule-suggestions/{sug_id}/decide",
        json={"action": "accept", "note": ""},
        headers=h,
    )
    assert accepted.status_code == 200, accepted.text

    denied = client.delete(f"/api/rule-suggestions/{sug_id}", headers=h)
    assert denied.status_code == 400
    assert "待审" in denied.json()["detail"]
