from __future__ import annotations

import os
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))

try:
    from apps.api.kb_routes import mount_kb_routes  # noqa: E402
except ImportError:  # uvicorn 以 apps.api.main 加载时
    from kb_routes import mount_kb_routes  # noqa: E402
from common.adapters import LocalFileStore  # noqa: E402
from common.models import AuditBatch, OrgScene, make_session_factory  # noqa: E402
from ingest.csv_parser import CsvDutyParser  # noqa: E402
from ingest.service import IngestService  # noqa: E402
from knowledge.store import KnowledgeStoreAdapter  # noqa: E402
from orchestrator.pipeline import AuditPipeline  # noqa: E402
from org.service import OrgService  # noqa: E402
from report.builder import ReportBuilder  # noqa: E402
from review.service import ReviewService  # noqa: E402
from weknora.api.page_flow_routes import mount_page_flow  # noqa: E402
from weknora.api.soft_compat_routes import mount_soft_compat  # noqa: E402
from weknora.api.v1_routes import mount_weknora_v1  # noqa: E402
from weknora.store.db import make_weknora_session_factory  # noqa: E402

DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_URL = os.getenv("DUTY_DB_URL", f"sqlite:///{(DATA_DIR / 'duty_platform.db').as_posix()}")
SessionLocal = make_session_factory(DB_URL)
WekSessionLocal = make_weknora_session_factory(DB_URL)
RULE_PACK = ROOT / "rules" / "v1_structural.yaml"
FILE_STORE = LocalFileStore(DATA_DIR / "files")

app = FastAPI(title="职责审核平台 API", version="0.3.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
mount_kb_routes(app, SessionLocal, DATA_DIR)
mount_soft_compat(app)
mount_page_flow(app, WekSessionLocal, DATA_DIR)
mount_weknora_v1(app, WekSessionLocal, DATA_DIR)


class SceneIn(BaseModel):
    code: str
    name: str
    framework_mounted: bool = False


class DecisionIn(BaseModel):
    status: str
    note: str = ""
    actor: str = "reviewer"


@app.get("/api/health")
def health():
    return {"ok": True, "db": DB_URL}


@app.get("/api/nav")
def nav():
    return {
        "modules": [
            {"id": "knowledge", "label": "知识库"},
            {"id": "ingest", "label": "解析引擎"},
            {"id": "chat", "label": "混合检索"},
            {"id": "agent", "label": "Agent"},
            {"id": "settings", "label": "API Key"},
            {"id": "auditDuty", "label": "职责审核(后)"},
        ],
        "weknora_api": "/api/v1",
    }


@app.post("/api/scenes")
def create_scene(body: SceneIn):
    with SessionLocal() as session:
        scene = OrgService(session).ensure_scene(body.code, body.name, body.framework_mounted)
        session.commit()
        return {
            "id": scene.id,
            "code": scene.code,
            "name": scene.name,
            "framework_mounted": scene.framework_mounted,
        }


@app.get("/api/scenes")
def list_scenes():
    with SessionLocal() as session:
        rows = session.query(OrgScene).all()
        return [
            {
                "id": s.id,
                "code": s.code,
                "name": s.name,
                "framework_mounted": s.framework_mounted,
                "framework_version": s.framework_version,
            }
            for s in rows
        ]


@app.post("/api/scenes/{scene_code}/import-org")
def import_org(scene_code: str, path: str):
    csv_path = Path(path)
    if not csv_path.exists():
        raise HTTPException(404, f"file not found: {path}")
    with SessionLocal() as session:
        org = OrgService(session)
        scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
        if scene is None:
            raise HTTPException(404, "scene not found")
        count = org.import_directory_csv(scene, csv_path)
        session.commit()
        return {"imported": count}


@app.get("/api/scenes/{scene_code}/departments")
def departments(scene_code: str):
    with SessionLocal() as session:
        depts = OrgService(session).list_departments(scene_code)
        return [
            {"code": d.code, "name": d.name, "type": d.dept_type, "summary": d.summary}
            for d in depts
        ]


@app.post("/api/scenes/{scene_code}/batches")
def create_batch(scene_code: str, name: str = "联审批次"):
    with SessionLocal() as session:
        scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
        if scene is None:
            raise HTTPException(404, "scene not found")
        batch = AuditBatch(
            scene_id=scene.id,
            name=name,
            framework_mounted=False,
            rule_pack_version="v1",
        )
        session.add(batch)
        session.commit()
        return {"id": batch.id, "name": batch.name, "status": batch.status}


@app.post("/api/batches/{batch_id}/ingest-csv")
def ingest_csv(batch_id: int, path: str):
    csv_path = Path(path)
    if not csv_path.exists():
        raise HTTPException(404, f"file not found: {path}")
    with SessionLocal() as session:
        batch = session.get(AuditBatch, batch_id)
        if batch is None:
            raise HTTPException(404, "batch not found")
        scene = session.get(OrgScene, batch.scene_id)
        assert scene is not None
        svc = IngestService(session, CsvDutyParser(), FILE_STORE)
        material, items, warnings = svc.ingest_file(
            scene_id=scene.id,
            scene_code=scene.code,
            batch_id=batch.id,
            path=csv_path,
        )
        session.commit()
        return {
            "material_id": material.id,
            "item_count": len(items),
            "pending_confirm": sum(1 for i in items if i.needs_confirm),
            "warnings": warnings,
        }


@app.post("/api/batches/{batch_id}/run")
def run_pipeline(batch_id: int):
    with SessionLocal() as session:
        # 阶段2挂接点：知识库只补证据；阶段1无库时适配器返回空
        pipeline = AuditPipeline(
            session,
            RULE_PACK,
            knowledge_store=KnowledgeStoreAdapter(session),
        )
        findings = pipeline.run_batch(batch_id)
        session.commit()
        return {
            "finding_count": len(findings),
            "findings": [
                {
                    "id": f.id,
                    "category": f.category,
                    "matter": f.matter,
                    "summary": f.summary,
                    "departments": f.departments,
                    "confidence": f.confidence,
                    "human_status": f.human_status,
                }
                for f in findings
            ],
        }


@app.get("/api/batches/{batch_id}/findings")
def list_findings(batch_id: int):
    with SessionLocal() as session:
        findings = ReviewService(session).list_findings(batch_id)
        return [
            {
                "id": f.id,
                "category": f.category,
                "matter": f.matter,
                "summary": f.summary,
                "departments": f.departments,
                "evidence": f.evidence,
                "confidence": f.confidence,
                "human_status": f.human_status,
                "human_note": f.human_note,
            }
            for f in findings
        ]


@app.post("/api/findings/{finding_id}/decision")
def decide(finding_id: int, body: DecisionIn):
    with SessionLocal() as session:
        finding = ReviewService(session).decide(finding_id, body.status, body.note, body.actor)
        session.commit()
        return {"id": finding.id, "human_status": finding.human_status}


@app.get("/api/batches/{batch_id}/report.md")
def report_md(batch_id: int):
    with SessionLocal() as session:
        return {"markdown": ReportBuilder(session).build_markdown(batch_id)}
