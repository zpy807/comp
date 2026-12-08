"""P3：按组织节点上传与单份预检。"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DUTIES_CSV = ROOT / "docs" / "samples" / "army-military-region" / "ground-truth" / "all-duties.csv"
ORG_CSV = ROOT / "docs" / "samples" / "army-military-region" / "org" / "organization-directory.csv"


@pytest.fixture()
def session_factory(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.models import make_session_factory

    return make_session_factory(f"sqlite:///{(tmp_path / 'up.db').as_posix()}")


def test_ingest_requires_enabled_org_node(session_factory, tmp_path):
    from common.adapters import LocalFileStore
    from ingest.csv_parser import CsvDutyParser
    from ingest.service import IngestService
    from org.service import OrgService

    with session_factory() as session:
        org = OrgService(session)
        scene = org.ensure_scene("army-military-region", "示例·某陆军军区")
        org.import_directory_csv(scene, ORG_CSV)
        node = org.find_node_by_name(scene.code, "参谋部")
        assert node is not None
        svc = IngestService(session, CsvDutyParser(), LocalFileStore(tmp_path / "files"))
        material, items, warnings, _ = svc.ingest_for_org_node(
            scene_id=scene.id,
            scene_code=scene.code,
            org_node_id=node.id,
            path=DUTIES_CSV,
            actor="tester",
        )
        session.commit()
        assert material.org_node_id == node.id
        assert material.org_path
        assert items
        assert material.precheck_report.get("status") in {"passed", "needs_confirm"}
        assert all(i.org_node_id == node.id for i in items)


def test_upload_api_rejects_missing_org_node(tmp_path, monkeypatch):
    import importlib
    import sys

    db = tmp_path / "api_up.db"
    monkeypatch.setenv("DUTY_DB_URL", f"sqlite:///{db.as_posix()}")
    monkeypatch.setenv("DUTY_LLM_ENABLED", "0")
    sys.path.insert(0, str(ROOT / "packages"))
    sys.path.insert(0, str(ROOT))
    for mod in ("apps.api.main", "apps.api.duty_routes"):
        if mod in sys.modules:
            del sys.modules[mod]
    import apps.api.main as main_mod

    importlib.reload(main_mod)
    from fastapi.testclient import TestClient

    client = TestClient(main_mod.app)
    client.post(
        "/api/scenes",
        json={"code": "up1", "name": "上传场景", "framework_mounted": False},
        headers={"Authorization": "Bearer admin"},
    )
    # 未传 org_node_id 时按文件名/场景自动归属，不应再 400
    r = client.post(
        "/api/materials",
        data={"scene_code": "up1"},
        files={"file": ("a.csv", b"x,y\n1,2\n", "text/csv")},
        headers={"Authorization": "Bearer admin"},
    )
    assert r.status_code == 200, r.text
    assert r.json().get("org_node_id")


def test_material_precheck_failed_without_items(session_factory, tmp_path):
    from common.models import Material
    from duty_engine.precheck import run_material_precheck
    from org.service import OrgService

    with session_factory() as session:
        org = OrgService(session)
        scene = org.ensure_scene("s", "S")
        root = org.create_node(scene.code, code="r", name="根", level_type="root")
        mat = Material(
            scene_id=scene.id,
            filename="empty.docx",
            org_node_id=root.id,
            org_path=root.path_cache,
            storage_path="",
            status="uploaded",
        )
        session.add(mat)
        session.commit()
        report = run_material_precheck(session, mat.id)
        assert report["status"] == "failed"
        codes = {i["code"] for i in report["issues"]}
        assert "no_duty_content" in codes or "unreadable" in codes
