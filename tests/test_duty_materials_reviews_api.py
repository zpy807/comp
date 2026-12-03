"""材料列表 / 样例入库 / 开联审 API（无批次）。"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ORG_CSV = ROOT / "docs" / "samples" / "army-military-region" / "org" / "organization-directory.csv"
DUTIES_CSV = ROOT / "docs" / "samples" / "army-military-region" / "ground-truth" / "all-duties.csv"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    import importlib
    import sys

    db = tmp_path / "mr.db"
    monkeypatch.setenv("DUTY_DB_URL", f"sqlite:///{db.as_posix()}")
    monkeypatch.setenv("DUTY_LLM_ENABLED", "0")
    monkeypatch.setenv("DUTY_DATA_DIR", str(tmp_path / "data"))
    sys.path.insert(0, str(ROOT / "packages"))
    sys.path.insert(0, str(ROOT))
    for mod in ("apps.api.main", "apps.api.duty_routes"):
        if mod in sys.modules:
            del sys.modules[mod]
    import apps.api.main as main_mod

    importlib.reload(main_mod)
    from fastapi.testclient import TestClient

    return TestClient(main_mod.app)


def test_sample_ingest_and_create_review(client):
    h = {"Authorization": "Bearer admin"}
    assert (
        client.post(
            "/api/scenes",
            json={"code": "army-military-region", "name": "军区", "framework_mounted": False},
            headers=h,
        ).status_code
        == 200
    )
    imp = client.post(
        "/api/scenes/army-military-region/import-org",
        params={"path": str(ORG_CSV)},
        headers=h,
    )
    assert imp.status_code == 200, imp.text

    sample = client.post(
        "/api/scenes/army-military-region/materials:ingest-sample",
        json={"path": str(DUTIES_CSV), "replace": True},
        headers=h,
    )
    assert sample.status_code == 200, sample.text
    assert sample.json()["count"] >= 2

    mats = client.get("/api/scenes/army-military-region/materials", headers=h)
    assert mats.status_code == 200
    ids = [m["id"] for m in mats.json() if m["item_count"] > 0][:2]
    assert len(ids) == 2

    created = client.post(
        "/api/reviews",
        json={"scene_code": "army-military-region", "name": "样例联审", "material_ids": ids},
        headers=h,
    )
    assert created.status_code == 200, created.text
    rid = created.json()["id"]

    ran = client.post(f"/api/reviews/{rid}/run", headers=h)
    assert ran.status_code == 200, ran.text
    assert ran.json()["finding_count"] >= 1

    detail = client.get(f"/api/reviews/{rid}", headers=h)
    assert detail.status_code == 200
    assert detail.json()["finding_count"] >= 1
