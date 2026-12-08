"""职责审核计划验收：CSV竖切、Word拆条、鉴权、落责查询、框架建议。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "docs" / "samples" / "army-military-region"
ORG_CSV = SAMPLE / "org" / "organization-directory.csv"
DUTIES_CSV = SAMPLE / "ground-truth" / "all-duties.csv"
EXPECTED = SAMPLE / "ground-truth" / "expected-findings.csv"
DOCX = SAMPLE / "duties" / "参谋部-职责清单.docx"


@pytest.fixture()
def duty_db(tmp_path, monkeypatch):
    db = tmp_path / "duty_test.db"
    monkeypatch.setenv("DUTY_DB_URL", f"sqlite:///{db.as_posix()}")
    monkeypatch.setenv("DUTY_LLM_ENABLED", "0")
    # 重新加载 main 以吃到新 DB
    import importlib
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    sys.path.insert(0, str(ROOT))
    if "apps.api.main" in sys.modules:
        del sys.modules["apps.api.main"]
    if "apps.api.duty_routes" in sys.modules:
        del sys.modules["apps.api.duty_routes"]
    import apps.api.main as main_mod

    importlib.reload(main_mod)
    return main_mod


def test_army_csv_slice_no_framework(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.adapters import LocalFileStore
    from common.models import AuditBatch, make_session_factory
    from eval.gold import compare_to_expected
    from ingest.csv_parser import CsvDutyParser
    from ingest.service import IngestService
    from orchestrator.pipeline import AuditPipeline
    from org.service import OrgService

    db = tmp_path / "slice.db"
    SessionLocal = make_session_factory(f"sqlite:///{db.as_posix()}")
    with SessionLocal() as session:
        org = OrgService(session)
        scene = org.ensure_scene("army-military-region", "示例·某陆军军区", False)
        org.import_directory_csv(scene, ORG_CSV)
        batch = AuditBatch(scene_id=scene.id, name="t", rule_pack_version="v1")
        session.add(batch)
        session.flush()
        material, items, warnings, _ = IngestService(
            session, CsvDutyParser(), LocalFileStore(tmp_path / "files")
        ).ingest_file(
            scene_id=scene.id,
            scene_code=scene.code,
            batch_id=batch.id,
            path=DUTIES_CSV,
        )
        findings = AuditPipeline(session, ROOT / "rules" / "v1_structural.yaml").run_batch(batch.id)
        score = compare_to_expected(
            [
                {
                    "category": f.category,
                    "matter": f.matter,
                    "summary": f.summary,
                    "departments": list(f.departments or []),
                }
                for f in findings
            ],
            EXPECTED,
        )
        filename = material.filename
        item_count = len(items)
        overlap = [f for f in findings if f.category == "overlap"]
        conflict_type = overlap[0].conflict_type if overlap else ""
        session.commit()
    assert filename.endswith(".csv")
    assert item_count > 20
    assert "F01" in score["hit"]
    assert "F02" in score["hit"]
    assert "F10" in score["hit"]
    assert "F11" in score["hit"]
    assert score["miss"] == []
    assert conflict_type


def test_docx_duty_parser():
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from ingest.docx_parser import DocxDutyParser

    assert DOCX.exists(), "样例 docx 缺失"
    items = DocxDutyParser().parse(DOCX, department_hint="参谋部")
    assert len(items) >= 5
    assert any(i["matter_title"] for i in items)
    assert any(i["source_ref"].startswith("参谋部") for i in items)
    assert any("主办" in i["role"] or "配合" in i["role"] for i in items)


def test_duty_api_auth_and_workbench(duty_db):
    client = TestClient(duty_db.app)
    headers = {"Authorization": "Bearer reviewer"}

    r = client.get("/api/nav", headers=headers)
    assert r.status_code == 200
    mods = [m["id"] for m in r.json()["modules"]]
    assert "dutyAudit" in mods
    assert r.json()["modules"][mods.index("dutyAudit")]["label"] == "职责审核"

    r = client.post(
        "/api/scenes",
        headers=headers,
        json={"code": "army-military-region", "name": "示例·某陆军军区", "framework_mounted": False},
    )
    assert r.status_code == 200

    r = client.post(
        f"/api/scenes/army-military-region/import-org?path={ORG_CSV.as_posix()}",
        headers=headers,
    )
    assert r.status_code == 200
    assert r.json()["imported"] >= 7

    r = client.post(
        "/api/scenes/army-military-region/batches?name=api-test",
        headers=headers,
    )
    batch_id = r.json()["id"]

    r = client.post(
        f"/api/batches/{batch_id}/ingest-csv?path={DUTIES_CSV.as_posix()}",
        headers=headers,
    )
    assert r.status_code == 200
    assert r.json()["item_count"] > 20

    r = client.post(f"/api/batches/{batch_id}/run", headers=headers)
    assert r.status_code == 200
    assert r.json()["finding_count"] > 0

    r = client.get(f"/api/batches/{batch_id}/findings", headers=headers)
    findings = r.json()
    assert any(f["category"] == "overlap" for f in findings)

    fid = findings[0]["id"]
    r = client.post(
        f"/api/findings/{fid}/decision",
        headers=headers,
        json={"status": "accepted", "note": "ok"},
    )
    assert r.status_code == 200

    r = client.post(
        f"/api/batches/{batch_id}/assign-query",
        headers=headers,
        json={"keyword": "年度军事训练"},
    )
    assert r.status_code == 200
    assert r.json()["status"] in {"unique_lead", "contested", "vacuum", "no_match"}

    r = client.get(f"/api/batches/{batch_id}/report.md", headers=headers)
    assert "仅内部审核使用" in r.json()["markdown"]

    # 待人审未处理不能定稿
    r = client.post(
        f"/api/batches/{batch_id}/finalize",
        headers={"Authorization": "Bearer approver"},
    )
    assert r.status_code == 400

    # 处理全部待审后再定稿
    for f in client.get(f"/api/batches/{batch_id}/findings", headers=headers).json():
        if f.get("human_status") == "pending":
            client.post(
                f"/api/findings/{f['id']}/decision",
                headers=headers,
                json={"status": "accepted", "note": "批量确认"},
            )

    r = client.post(
        f"/api/batches/{batch_id}/finalize",
        headers={"Authorization": "Bearer submitter"},
    )
    assert r.status_code == 403

    r = client.post(
        f"/api/batches/{batch_id}/finalize",
        headers={"Authorization": "Bearer approver"},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "finalized"


def test_framework_proposal_flow(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.adapters import LocalFileStore
    from common.models import AuditBatch, make_session_factory
    from framework.proposals import FrameworkProposalService
    from ingest.csv_parser import CsvDutyParser
    from ingest.service import IngestService
    from org.service import OrgService

    fw = tmp_path / "framework_config.yaml"
    fw.write_text(
        "scenes:\n  army-military-region:\n    mounted: false\n    version: v1\n    easy_cross_matters: []\n",
        encoding="utf-8",
    )
    db = tmp_path / "fw.db"
    SessionLocal = make_session_factory(f"sqlite:///{db.as_posix()}")
    with SessionLocal() as session:
        org = OrgService(session)
        scene = org.ensure_scene("army-military-region", "军区", False)
        org.import_directory_csv(scene, ORG_CSV)
        batch = AuditBatch(scene_id=scene.id, name="fw")
        session.add(batch)
        session.flush()
        IngestService(session, CsvDutyParser(), LocalFileStore(tmp_path / "f")).ingest_file(
            scene_id=scene.id,
            scene_code=scene.code,
            batch_id=batch.id,
            path=DUTIES_CSV,
        )
        svc = FrameworkProposalService(session, fw)
        props = svc.propose_from_batch(scene.code, batch.id, actor="reviewer")
        assert props
        p = props[0]
        resolved = svc.resolve(p.id, True, actor="approver", note="采纳")
        assert resolved.status == "accepted"
        text = fw.read_text(encoding="utf-8")
        assert "mounted: true" in text
        assert (p.payload or {}).get("matter")
        session.commit()


def test_material_version_diff_and_framework_omission(tmp_path):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    from common.adapters import LocalFileStore, NullKnowledgeStore
    from common.models import AuditBatch, make_session_factory
    from framework.store import ConfigFrameworkStore
    from ingest.csv_parser import CsvDutyParser
    from ingest.service import IngestService
    from orchestrator.pipeline import AuditPipeline
    from org.service import OrgService
    from review.service import ReviewService

    fw = tmp_path / "fw.yaml"
    fw.write_text(
        "scenes:\n  army-military-region:\n    mounted: true\n    version: v1-test\n"
        "    easy_cross_matters:\n      - 营区消防设施维护与演练组织\n",
        encoding="utf-8",
    )
    db = tmp_path / "ver.db"
    SessionLocal = make_session_factory(f"sqlite:///{db.as_posix()}")
    with SessionLocal() as session:
        org = OrgService(session)
        scene = org.ensure_scene("army-military-region", "军区", True)
        org.import_directory_csv(scene, ORG_CSV)
        batch = AuditBatch(scene_id=scene.id, name="ver")
        session.add(batch)
        session.flush()
        ingest = IngestService(session, CsvDutyParser(), LocalFileStore(tmp_path / "files"))
        material, _, _, _ = ingest.ingest_file(
            scene_id=scene.id,
            scene_code=scene.code,
            batch_id=batch.id,
            path=DUTIES_CSV,
            department_hint="全量",
        )
        # 再传一版（同部门替换）触发版本
        _, _, _, diff = ingest.ingest_file(
            scene_id=scene.id,
            scene_code=scene.code,
            batch_id=batch.id,
            path=DUTIES_CSV,
            department_hint="全量",
            replace_department=True,
        )
        assert material.version == 2
        assert diff is not None
        findings = AuditPipeline(
            session,
            ROOT / "rules" / "v1_structural.yaml",
            framework_store=ConfigFrameworkStore(fw),
            knowledge_store=NullKnowledgeStore(),
        ).run_batch(batch.id)
        assert any(f.category == "omission" and "消防" in f.matter for f in findings)
        d = ReviewService(session).material_diff(material.id, 1, 2)
        assert "diff" in d
        session.commit()


def test_synonym_cluster_and_llm_off(tmp_path, monkeypatch):
    import sys

    sys.path.insert(0, str(ROOT / "packages"))
    monkeypatch.setenv("DUTY_LLM_ENABLED", "0")
    from common.models import DutyItem
    from duty_engine.cluster import cluster_items, jaccard
    from duty_engine.llm_suggest import get_llm_client

    assert jaccard("年度军事训练计划", "年度军事训练计划统筹") > 0.5
    items = [
        DutyItem(
            id=1,
            scene_id=1,
            batch_id=1,
            department_name="A",
            matter_title="年度军事训练计划统筹拟制",
            duty_text="负责统筹",
            role="主办",
        ),
        DutyItem(
            id=2,
            scene_id=1,
            batch_id=1,
            department_name="B",
            matter_title="年度军事训练计划统筹",
            duty_text="组织拟制",
            role="主办",
        ),
    ]
    # 非 ORM 持久化对象：手动设 id
    for i, it in enumerate(items, 1):
        it.id = i
    clusters = cluster_items(items, threshold=0.5, enabled=True)
    assert len(clusters) == 1
    assert get_llm_client().suggest("vague") == ""
