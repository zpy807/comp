from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel

from auth.service import AuthService
from common.adapters import LocalFileStore
from common.models import AuditBatch, DutyItem, OrgScene
from common.platform_models import User
from duty_engine.assign import query_accountability
from framework.proposals import FrameworkProposalService
from framework.store import ConfigFrameworkStore
from ingest.duty_parser import DutyParserDispatcher
from ingest.service import IngestService
from knowledge.store import KnowledgeStoreAdapter
from orchestrator.pipeline import AuditPipeline
from org.service import OrgService
from report.builder import ReportBuilder
from review.service import ReviewService

router = APIRouter(tags=["duty-audit"])


class SceneIn(BaseModel):
    code: str
    name: str
    framework_mounted: bool = False


class DecisionIn(BaseModel):
    status: str
    note: str = ""


class AssignIn(BaseModel):
    keyword: str


class ProposalResolveIn(BaseModel):
    accept: bool
    note: str = ""


class PathIn(BaseModel):
    path: str
    department_hint: str = ""
    replace_department: bool = False


class DutyItemPatch(BaseModel):
    seq: str | None = None
    department_name: str | None = None
    office_name: str | None = None
    matter_title: str | None = None
    duty_text: str | None = None
    role: str | None = None
    basis: str | None = None
    remark: str | None = None
    needs_confirm: bool | None = None


class BatchAssignIn(BaseModel):
    assignee: str


class BatchReturnIn(BaseModel):
    note: str


class ImpactIn(BaseModel):
    matter: str


def _current_user(session, authorization: str | None, x_api_key: str | None) -> tuple[User, list[str] | None]:
    auth = AuthService(session)
    auth.seed_defaults()
    if x_api_key:
        user, scopes = auth.get_by_token(x_api_key)
        if user is None:
            raise HTTPException(401, "invalid api key")
        return user, scopes
    if authorization and authorization.lower().startswith("bearer "):
        username = authorization.split(" ", 1)[1].strip()
        try:
            return auth.login(username), None
        except ValueError as exc:
            raise HTTPException(401, str(exc)) from exc
    return auth.login("admin"), None


def _require(session, user: User, perm: str, scopes: list[str] | None) -> None:
    try:
        AuthService(session).require(user, perm, scopes)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc


def mount_duty_routes(app, session_factory, data_dir: Path, rule_pack: Path, root: Path) -> None:
    file_store = LocalFileStore(data_dir / "files")
    framework_config = root / "rules" / "framework_config.yaml"

    def auth_deps(authorization, x_api_key, session, perm: str):
        user, scopes = _current_user(session, authorization, x_api_key)
        _require(session, user, perm, scopes)
        return user

    @router.post("/api/scenes")
    def create_scene(
        body: SceneIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:write")
            scene = OrgService(session).ensure_scene(body.code, body.name, body.framework_mounted)
            session.commit()
            return {
                "id": scene.id,
                "code": scene.code,
                "name": scene.name,
                "framework_mounted": scene.framework_mounted,
                "actor": user.username,
            }

    @router.get("/api/scenes")
    def list_scenes(
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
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

    @router.post("/api/scenes/{scene_code}/import-org")
    def import_org(
        scene_code: str,
        path: str,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        csv_path = Path(path)
        if not csv_path.exists():
            raise HTTPException(404, f"file not found: {path}")
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            org = OrgService(session)
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "scene not found")
            count = org.import_directory_csv(scene, csv_path)
            session.commit()
            return {"imported": count}

    @router.get("/api/scenes/{scene_code}/departments")
    def departments(
        scene_code: str,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            depts = OrgService(session).list_departments(scene_code)
            return [
                {"code": d.code, "name": d.name, "type": d.dept_type, "summary": d.summary}
                for d in depts
            ]

    @router.post("/api/scenes/{scene_code}/batches")
    def create_batch(
        scene_code: str,
        name: str = "联审批次",
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "scene not found")
            batch = AuditBatch(
                scene_id=scene.id,
                name=name,
                status="draft",
                framework_mounted=False,
                rule_pack_version="v1",
            )
            session.add(batch)
            session.commit()
            return {"id": batch.id, "name": batch.name, "status": batch.status}

    @router.get("/api/scenes/{scene_code}/batches")
    def list_batches(
        scene_code: str,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "scene not found")
            rows = (
                session.query(AuditBatch)
                .filter_by(scene_id=scene.id)
                .order_by(AuditBatch.id.desc())
                .all()
            )
            return [
                {
                    "id": b.id,
                    "name": b.name,
                    "status": b.status,
                    "framework_mounted": b.framework_mounted,
                    "framework_version": b.framework_version,
                    "rule_pack_version": b.rule_pack_version,
                    "model_version": b.model_version,
                    "created_at": b.created_at.isoformat() if b.created_at else None,
                }
                for b in rows
            ]

    @router.get("/api/batches/{batch_id}")
    def get_batch(
        batch_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            batch = session.get(AuditBatch, batch_id)
            if batch is None:
                raise HTTPException(404, "batch not found")
            scene = session.get(OrgScene, batch.scene_id)
            item_count = session.query(DutyItem).filter_by(batch_id=batch_id).count()
            pending = session.query(DutyItem).filter_by(batch_id=batch_id, needs_confirm=True).count()
            return {
                "id": batch.id,
                "name": batch.name,
                "status": batch.status,
                "scene_code": scene.code if scene else None,
                "scene_name": scene.name if scene else None,
                "framework_mounted": batch.framework_mounted,
                "framework_version": batch.framework_version,
                "rule_pack_version": batch.rule_pack_version,
                "model_version": batch.model_version,
                "item_count": item_count,
                "pending_confirm": pending,
                "assignee": batch.assignee,
                "return_note": batch.return_note,
                "precheck": batch.precheck_report or {},
                "pipeline_trace": batch.pipeline_trace or [],
            }

    def _ingest_path(session, batch_id: int, path: Path, department_hint: str, replace: bool, actor: str):
        batch = session.get(AuditBatch, batch_id)
        if batch is None:
            raise HTTPException(404, "batch not found")
        scene = session.get(OrgScene, batch.scene_id)
        assert scene is not None
        svc = IngestService(session, DutyParserDispatcher(), file_store)
        material, items, warnings, version_diff = svc.ingest_file(
            scene_id=scene.id,
            scene_code=scene.code,
            batch_id=batch.id,
            path=path,
            department_hint=department_hint,
            actor=actor,
            replace_department=replace,
        )
        return {
            "material_id": material.id,
            "version": material.version,
            "item_count": len(items),
            "pending_confirm": sum(1 for i in items if i.needs_confirm),
            "warnings": warnings,
            "version_diff": version_diff,
        }

    @router.post("/api/batches/{batch_id}/ingest-csv")
    def ingest_csv(
        batch_id: int,
        path: str,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        csv_path = Path(path)
        if not csv_path.exists():
            raise HTTPException(404, f"file not found: {path}")
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:upload")
            result = _ingest_path(session, batch_id, csv_path, "", False, user.username)
            session.commit()
            return result

    @router.post("/api/batches/{batch_id}/ingest-path")
    def ingest_path(
        batch_id: int,
        body: PathIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        p = Path(body.path)
        if not p.exists():
            raise HTTPException(404, f"file not found: {body.path}")
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:upload")
            result = _ingest_path(
                session, batch_id, p, body.department_hint, body.replace_department, user.username
            )
            session.commit()
            return result

    @router.post("/api/batches/{batch_id}/ingest-file")
    async def ingest_file(
        batch_id: int,
        file: UploadFile = File(...),
        department_hint: str = Form(""),
        replace_department: bool = Form(False),
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        suffix = Path(file.filename or "upload.bin").suffix
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp_path = Path(tmp.name)
            shutil.copyfileobj(file.file, tmp)
        try:
            # 用原始文件名落盘
            named = tmp_path.with_name(Path(file.filename or tmp_path.name).name)
            if named != tmp_path:
                shutil.move(str(tmp_path), str(named))
                tmp_path = named
            with session_factory() as session:
                user = auth_deps(authorization, x_api_key, session, "duty:upload")
                result = _ingest_path(
                    session,
                    batch_id,
                    tmp_path,
                    department_hint,
                    replace_department,
                    user.username,
                )
                session.commit()
                return result
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    @router.post("/api/batches/{batch_id}/run")
    def run_pipeline(
        batch_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:write")
            from rules_gov.service import RulePackGov

            active_pack = RulePackGov(session, root / "rules").active_path()
            pipeline = AuditPipeline(
                session,
                active_pack,
                framework_store=ConfigFrameworkStore(framework_config),
                knowledge_store=KnowledgeStoreAdapter(session),
            )
            findings = pipeline.run_batch(batch_id, actor=user.username)
            batch = session.get(AuditBatch, batch_id)
            session.commit()
            return {
                "finding_count": len(findings),
                "precheck": batch.precheck_report if batch else {},
                "pipeline_trace": batch.pipeline_trace if batch else [],
                "severity": {
                    "red": sum(1 for f in findings if f.severity == "red"),
                    "yellow": sum(1 for f in findings if f.severity == "yellow"),
                },
                "findings": [
                    {
                        "id": f.id,
                        "category": f.category,
                        "matter": f.matter,
                        "summary": f.summary,
                        "departments": f.departments,
                        "confidence": f.confidence,
                        "conflict_type": f.conflict_type,
                        "severity": f.severity,
                        "review_hint": f.review_hint,
                        "channels": f.channels,
                        "needs_human": f.needs_human,
                        "human_status": f.human_status,
                    }
                    for f in findings
                ],
            }

    @router.get("/api/batches/{batch_id}/findings")
    def list_findings(
        batch_id: int,
        category: str | None = None,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            findings = ReviewService(session).list_findings(batch_id, category=category)
            return [
                {
                    "id": f.id,
                    "category": f.category,
                    "matter": f.matter,
                    "summary": f.summary,
                    "departments": f.departments,
                    "evidence": f.evidence,
                    "confidence": f.confidence,
                    "conflict_type": f.conflict_type,
                    "cluster_key": f.cluster_key,
                    "llm_suggestion": f.llm_suggestion,
                    "severity": f.severity,
                    "review_hint": f.review_hint,
                    "strategy_trace": f.strategy_trace,
                    "channels": f.channels,
                    "needs_human": f.needs_human,
                    "human_status": f.human_status,
                    "human_note": f.human_note,
                }
                for f in findings
            ]

    @router.get("/api/batches/{batch_id}/pipeline")
    def pipeline_status(
        batch_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            batch = session.get(AuditBatch, batch_id)
            if batch is None:
                raise HTTPException(404, "batch not found")
            from duty_engine.agent_tools import AuditToolRegistry
            from duty_engine.rules import StructuralRuleEngine

            tools = AuditToolRegistry(session, StructuralRuleEngine(rule_pack)).list_tools()
            return {
                "batch_id": batch_id,
                "status": batch.status,
                "precheck": batch.precheck_report or {},
                "pipeline_trace": batch.pipeline_trace or [],
                "tools": tools,
                "framework_mounted": batch.framework_mounted,
                "framework_version": batch.framework_version,
                "rule_pack_version": batch.rule_pack_version,
                "model_version": batch.model_version,
            }

    @router.get("/api/batches/{batch_id}/pending-items")
    def pending_items(
        batch_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            items = ReviewService(session).list_pending_items(batch_id)
            return [
                {
                    "id": i.id,
                    "department_name": i.department_name,
                    "office_name": i.office_name,
                    "matter_title": i.matter_title,
                    "duty_text": i.duty_text,
                    "role": i.role,
                    "basis": i.basis,
                    "remark": i.remark,
                    "source_ref": i.source_ref,
                    "needs_confirm": i.needs_confirm,
                }
                for i in items
            ]

    @router.patch("/api/duty-items/{item_id}")
    def patch_duty_item(
        item_id: int,
        body: DutyItemPatch,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:write")
            patch = body.model_dump(exclude_none=True)
            try:
                item = ReviewService(session).update_duty_item(item_id, patch, actor=user.username)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            session.commit()
            return {"id": item.id, "needs_confirm": item.needs_confirm, "matter_title": item.matter_title}

    @router.post("/api/duty-items/{item_id}/confirm")
    def confirm_duty_item(
        item_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:write")
            try:
                item = ReviewService(session).confirm_duty_item(item_id, actor=user.username)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            session.commit()
            return {"id": item.id, "needs_confirm": item.needs_confirm}

    @router.post("/api/batches/{batch_id}/assign")
    def assign_batch(
        batch_id: int,
        body: BatchAssignIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:write")
            batch = ReviewService(session).assign_batch(batch_id, body.assignee, actor=user.username)
            session.commit()
            return {"id": batch.id, "assignee": batch.assignee, "status": batch.status}

    @router.post("/api/batches/{batch_id}/return")
    def return_batch(
        batch_id: int,
        body: BatchReturnIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:decide")
            batch = ReviewService(session).return_batch(batch_id, body.note, actor=user.username)
            session.commit()
            return {"id": batch.id, "status": batch.status, "return_note": batch.return_note}

    @router.post("/api/batches/{batch_id}/change-impact")
    def change_impact(
        batch_id: int,
        body: ImpactIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            return ReviewService(session).change_impact(batch_id, body.matter)

    @router.get("/api/materials/{material_id}/versions")
    def material_versions(
        material_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            vers = ReviewService(session).list_material_versions(material_id)
            return [
                {
                    "id": v.id,
                    "version": v.version,
                    "filename": v.filename,
                    "note": v.note,
                    "item_count": len(v.item_snapshot or []),
                }
                for v in vers
            ]

    @router.get("/api/batches/{batch_id}/materials")
    def list_materials(
        batch_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            mats = ReviewService(session).list_materials(batch_id)
            return [
                {
                    "id": m.id,
                    "department_name": m.department_name,
                    "filename": m.filename,
                    "version": m.version,
                    "material_type": m.material_type,
                    "status": m.status,
                }
                for m in mats
            ]

    @router.get("/api/materials/{material_id}/diff")
    def material_diff(
        material_id: int,
        from_version: int,
        to_version: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            try:
                return ReviewService(session).material_diff(material_id, from_version, to_version)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.post("/api/findings/{finding_id}/decision")
    def decide(
        finding_id: int,
        body: DecisionIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:decide")
            try:
                finding = ReviewService(session).decide(
                    finding_id, body.status, body.note, actor=user.username
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            session.commit()
            return {
                "id": finding.id,
                "human_status": finding.human_status,
                "severity": finding.severity,
                "needs_human": finding.needs_human,
            }

    @router.post("/api/batches/{batch_id}/finalize")
    def finalize(
        batch_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:finalize")
            try:
                batch = ReviewService(session).finalize_batch(batch_id, actor=user.username)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            session.commit()
            return {"id": batch.id, "status": batch.status}

    @router.get("/api/batches/{batch_id}/report.md")
    def report_md(
        batch_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            return {"markdown": ReportBuilder(session).build_markdown(batch_id)}

    @router.post("/api/batches/{batch_id}/assign-query")
    def assign_query(
        batch_id: int,
        body: AssignIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            result = query_accountability(session, batch_id, body.keyword)
            session.commit()
            return result

    @router.post("/api/scenes/{scene_code}/framework/propose-from-batch")
    def propose_from_batch(
        scene_code: str,
        batch_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:write")
            svc = FrameworkProposalService(session, framework_config)
            props = svc.propose_from_batch(scene_code, batch_id, actor=user.username)
            session.commit()
            return {"count": len(props), "ids": [p.id for p in props]}

    @router.post("/api/scenes/{scene_code}/framework/propose-from-kb")
    def propose_from_kb(
        scene_code: str,
        kb_id: int | None = None,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:write")
            svc = FrameworkProposalService(session, framework_config)
            props = svc.propose_from_knowledge(scene_code, kb_id=kb_id, actor=user.username)
            session.commit()
            return {"count": len(props), "ids": [p.id for p in props]}

    @router.get("/api/scenes/{scene_code}/framework/proposals")
    def list_proposals(
        scene_code: str,
        status: str | None = "pending",
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            props = FrameworkProposalService(session, framework_config).list_proposals(scene_code, status)
            return [
                {
                    "id": p.id,
                    "proposal_type": p.proposal_type,
                    "payload": p.payload,
                    "status": p.status,
                    "proposed_by": p.proposed_by,
                }
                for p in props
            ]

    @router.post("/api/framework/proposals/{proposal_id}/resolve")
    def resolve_proposal(
        proposal_id: int,
        body: ProposalResolveIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:finalize")
            try:
                p = FrameworkProposalService(session, framework_config).resolve(
                    proposal_id, body.accept, actor=user.username, note=body.note
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            # 若采纳，同步场景挂载标记
            if body.accept:
                scene = session.query(OrgScene).filter_by(code=p.scene_code).one_or_none()
                if scene is not None:
                    scene.framework_mounted = True
                    fw = ConfigFrameworkStore(framework_config)
                    scene.framework_version = fw.get_effective_version(p.scene_code)
            session.commit()
            return {"id": p.id, "status": p.status}

    app.include_router(router)
