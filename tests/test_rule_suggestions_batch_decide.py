# -*- coding: utf-8 -*-
"""待审规则：按 id 列表批量生效 / 批量拒绝。"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db = tmp_path / "batch_decide.db"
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


def _seed(client):
    h = {"Authorization": "Bearer admin"}
    assert (
        client.post(
            "/api/scenes",
            json={"code": "batch-sc", "name": "批量场景"},
            headers=h,
        ).status_code
        == 200
    )
    root = client.post(
        "/api/scenes/batch-sc/org-nodes",
        json={"code": "root", "name": "根", "level_type": "root"},
        headers=h,
    ).json()
    dept = client.post(
        "/api/scenes/batch-sc/org-nodes",
        json={
            "code": "staff",
            "name": "参谋部",
            "level_type": "department",
            "parent_id": root["id"],
        },
        headers=h,
    ).json()
    ids = []
    for i in range(3):
        r = client.post(
            "/api/scenes/batch-sc/rule-suggestions",
            json={
                "name": f"草稿{i}",
                "check_type": "vague",
                "owner_dept_id": dept["id"],
                "intent": f"查什么{i}",
                "decide": f"怎样算违规{i}",
                "look_for": ["有关"],
                "source_ref": "测试",
            },
            headers=h,
        )
        assert r.status_code == 200, r.text
        ids.append(r.json()["id"])
    return h, dept["id"], ids


def test_batch_accept(client):
    h, _dept_id, ids = _seed(client)
    r = client.post(
        "/api/scenes/batch-sc/rule-suggestions:batch-decide",
        json={"suggestion_ids": ids[:2], "action": "accept", "note": ""},
        headers=h,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] == 2
    assert body["failed_count"] == 0

    pending = client.get(
        "/api/scenes/batch-sc/rule-suggestions?status=pending",
        headers=h,
    ).json()
    assert {s["id"] for s in pending} == {ids[2]}

    rules = client.get("/api/scenes/batch-sc/rules", headers=h).json()
    assert len(rules) >= 2


def test_batch_reject_requires_note(client):
    h, _dept_id, ids = _seed(client)
    bad = client.post(
        "/api/scenes/batch-sc/rule-suggestions:batch-decide",
        json={"suggestion_ids": ids, "action": "reject", "note": ""},
        headers=h,
    )
    assert bad.status_code == 400

    ok = client.post(
        "/api/scenes/batch-sc/rule-suggestions:batch-decide",
        json={"suggestion_ids": ids, "action": "reject", "note": "批量不适用"},
        headers=h,
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["ok"] == 3
    pending = client.get(
        "/api/scenes/batch-sc/rule-suggestions?status=pending",
        headers=h,
    ).json()
    assert pending == []
