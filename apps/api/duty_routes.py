from __future__ import annotations

import mimetypes
import shutil
import tempfile
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from auth.service import AuthService
from common.adapters import LocalFileStore
from common.models import AuditBatch, DutyItem, Material, OrgScene
from common.platform_models import User
from duty_engine.assign import query_accountability
from framework.proposals import FrameworkProposalService
from framework.store import ConfigFrameworkStore
from ingest.duty_parser import DutyParserDispatcher
from ingest.service import IngestService
from knowledge.store import KnowledgeStoreAdapter
from orchestrator.pipeline import AuditPipeline
from org.service import OrgService, upsert_review_rule
from report.builder import ReportBuilder
from review.service import ReviewService

router = APIRouter(tags=["duty-audit"])


class SceneIn(BaseModel):
    code: str
    name: str
    framework_mounted: bool = False


class OrgNodeIn(BaseModel):
    code: str
    name: str
    level_type: str = "department"
    parent_id: int | None = None
    aliases: list[str] = []
    sort_order: int = 0


class OrgNodeUpdateIn(BaseModel):
    name: str | None = None
    level_type: str | None = None
    aliases: list[str] | None = None
    sort_order: int | None = None
    parent_id: int | None = None
    move_parent: bool = False


class OrgOutlineIn(BaseModel):
    text: str
    replace: bool = False


class ReviewRuleIn(BaseModel):
    rule_key: str = ""  # 可空：默认用名称，始终下级覆盖上级
    version: str = "v1"
    name: str = ""
    check_type: str
    owner_dept_id: int | None = None
    scope_level: str = "*"
    scope_dept_ids: list[int] = []
    scope_all_in_level: bool = False
    overrides_parent: bool = True
    definition: dict = {}
    enabled: bool = True


class RuleCheckTypeIn(BaseModel):
    code: str
    label: str
    hint: str = ""
    severity_default: str = "minor"
    sort_order: int = 100
    enabled: bool = True


class RuleCheckTypePatchIn(BaseModel):
    label: str | None = None
    hint: str | None = None
    severity_default: str | None = None
    sort_order: int | None = None
    enabled: bool | None = None


class ReviewRulePatchIn(BaseModel):
    name: str | None = None
    enabled: bool | None = None
    owner_dept_id: int | None = None
    scope_level: str | None = None
    scope_dept_ids: list[int] | None = None
    scope_all_in_level: bool | None = None
    overrides_parent: bool | None = None
    definition: dict | None = None


class DecisionIn(BaseModel):
    status: str
    note: str = ""
    expected_version: int | None = None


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


class ReviewCreateIn(BaseModel):
    scene_code: str
    name: str = "交叉联审"
    material_ids: list[int]


class RuleProposeIn(BaseModel):
    matters: list[str]
    source_refs: list[dict] = []
    scope_level: str = "*"
    owner_dept_id: int | None = None


class ManualRuleSuggestionIn(BaseModel):
    """手工维护：写入待审队列（不直接生效）。"""

    name: str
    check_type: str
    owner_dept_id: int
    intent: str = ""
    decide: str = ""
    look_for: list[str] = []
    pass_example: str = ""
    fail_example: str = ""
    evidence_need: str = "必须引用职责原文短句"
    severity: str = ""
    source_ref: str = "人工维护"


class RuleExtractFromKbIn(BaseModel):
    kb_id: int | None = None
    document_id: int | None = None


class PowerListBootstrapIn(BaseModel):
    path: str
    # 规则管理入口默认只抽规则/补组织，不写材料库；材料应在「审核」页单独上传
    ingest_items: bool = False
    extract_rules: bool = True
    force_create_org: bool = False
    replace_materials: bool = False
    # 默认开启：用大模型推断部门上下级并改挂
    infer_org_hierarchy: bool = True


class RuleSuggestionDecideIn(BaseModel):
    action: str  # accept | reject | edit_accept
    note: str = ""
    patch: dict | None = None


class RuleSuggestionBatchDecideIn(BaseModel):
    """对待审草稿批量接受/拒绝。"""

    suggestion_ids: list[int]
    action: str  # accept | reject
    note: str = ""


class RulesBatchEnableIn(BaseModel):
    owner_dept_id: int
    enabled: bool = True
    include_descendants: bool = False


class FeedbackPromoteIn(BaseModel):
    min_count: int = 1


class WorkTopicIn(BaseModel):
    title: str
    aliases: list[str] = []


class MaterialPathIn(BaseModel):
    org_node_id: int
    path: str
    replace: bool = False


class SampleIngestIn(BaseModel):
    path: str = "docs/samples/army-military-region/ground-truth/all-duties.csv"
    replace: bool = True


class ReviewAssignQueryIn(BaseModel):
    keyword: str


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
            org = OrgService(session)
            if org.repair_blank_scene_codes():
                session.commit()
            rows = session.query(OrgScene).order_by(OrgScene.id).all()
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
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            count = org.import_directory_csv(scene, csv_path)
            session.commit()
            return {"imported": count}

    @router.post("/api/scenes/{scene_code}/import-org-file")
    async def import_org_file(
        scene_code: str,
        file: UploadFile = File(...),
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        raw = await file.read()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise HTTPException(400, "组织名录文件须为 UTF-8 文本 CSV") from exc
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            try:
                count = OrgService(session).import_directory_csv_text(scene, text)
            except Exception as exc:
                raise HTTPException(400, f"导入失败：{exc}") from exc
            session.commit()
            return {"imported": count, "filename": file.filename}

    @router.post("/api/scenes/{scene_code}/org-outline")
    def import_org_outline(
        scene_code: str,
        body: OrgOutlineIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            try:
                count = OrgService(session).import_outline_text(
                    scene, body.text, replace=body.replace
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            session.commit()
            return {"imported": count, "replace": body.replace}

    @router.post("/api/scenes/{scene_code}/bootstrap-from-power-list")
    def bootstrap_from_power_list_path(
        scene_code: str,
        body: PowerListBootstrapIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        """从权责清单路径冷启动：补组织树、抽规则草稿；默认不写材料库。"""
        from ingest.power_list_bootstrap import bootstrap_from_power_list

        xlsx_path = Path(body.path)
        if not xlsx_path.is_absolute():
            xlsx_path = (root / body.path).resolve()
        if not xlsx_path.exists():
            raise HTTPException(404, f"file not found: {body.path}")
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:write")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            try:
                result = bootstrap_from_power_list(
                    session,
                    scene=scene,
                    path=xlsx_path,
                    file_store=file_store,
                    actor=user.username,
                    ingest_items=body.ingest_items,
                    extract_rules=body.extract_rules,
                    force_create_org=body.force_create_org,
                    replace_materials=body.replace_materials,
                    infer_org_hierarchy=body.infer_org_hierarchy,
                )
            except Exception as exc:
                raise HTTPException(400, f"权责清单冷启动失败：{exc}") from exc
            session.commit()
            return result

    @router.post("/api/scenes/{scene_code}/bootstrap-from-power-list-file")
    async def bootstrap_from_power_list_file(
        scene_code: str,
        extract_rules: Annotated[bool, Form()] = True,
        force_create_org: Annotated[bool, Form()] = False,
        infer_org_hierarchy: Annotated[bool, Form()] = True,
        file: UploadFile = File(...),
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        """上传权责清单：补组织、抽规则待审；不写入材料库（材料请在审核页上传）。"""
        from ingest.power_list_bootstrap import bootstrap_from_power_list

        suffix = Path(file.filename or "power.xlsx").suffix.lower()
        if suffix not in {".xlsx", ".xlsm", ".docx", ".doc", ".pdf", ".csv"}:
            raise HTTPException(415, "仅支持 .xlsx / .xlsm / .docx / .pdf / .csv")
        # 保留原始文件名，便于规则出处可读
        tmp_dir = Path(tempfile.mkdtemp(prefix="power_list_"))
        tmp_path = tmp_dir / (file.filename or f"upload{suffix}")
        try:
            with tmp_path.open("wb") as out:
                shutil.copyfileobj(file.file, out)
            with session_factory() as session:
                user = auth_deps(authorization, x_api_key, session, "duty:write")
                scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
                if scene is None:
                    raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
                try:
                    result = bootstrap_from_power_list(
                        session,
                        scene=scene,
                        path=tmp_path,
                        file_store=file_store,
                        actor=user.username,
                        ingest_items=False,
                        extract_rules=extract_rules,
                        force_create_org=force_create_org,
                        replace_materials=False,
                        infer_org_hierarchy=infer_org_hierarchy,
                    )
                except Exception as exc:
                    raise HTTPException(400, f"权责清单冷启动失败：{exc}") from exc
                session.commit()
                result["filename"] = file.filename
                return result
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    @router.post("/api/scenes/{scene_code}/rule-suggestions:extract-from-power-list")
    def extract_rules_from_power_list(
        scene_code: str,
        body: PowerListBootstrapIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        """只解析并抽规则（不入库材料）；无组织时仍会建树。"""
        from ingest.power_list_bootstrap import bootstrap_from_power_list

        xlsx_path = Path(body.path)
        if not xlsx_path.is_absolute():
            xlsx_path = (root / body.path).resolve()
        if not xlsx_path.exists():
            raise HTTPException(404, f"file not found: {body.path}")
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:write")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            try:
                result = bootstrap_from_power_list(
                    session,
                    scene=scene,
                    path=xlsx_path,
                    file_store=file_store,
                    actor=user.username,
                    ingest_items=False,
                    extract_rules=True,
                    force_create_org=body.force_create_org,
                    replace_materials=False,
                    infer_org_hierarchy=body.infer_org_hierarchy,
                )
            except Exception as exc:
                raise HTTPException(400, f"权责清单抽规则失败：{exc}") from exc
            session.commit()
            return {
                "org": result.get("org"),
                "parse": result.get("parse"),
                "rules": result.get("rules"),
            }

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

    @router.get("/api/scenes/{scene_code}/org-tree")
    def org_tree(
        scene_code: str,
        only_enabled: bool = False,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            return OrgService(session).get_org_tree(scene_code, only_enabled=only_enabled)

    @router.post("/api/scenes/{scene_code}/org-nodes")
    def create_org_node(
        scene_code: str,
        body: OrgNodeIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            try:
                node = OrgService(session).create_node(
                    scene_code,
                    code=body.code,
                    name=body.name,
                    level_type=body.level_type,
                    parent_id=body.parent_id,
                    aliases=body.aliases,
                    sort_order=body.sort_order,
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            session.commit()
            return {
                "id": node.id,
                "code": node.code,
                "name": node.name,
                "level_type": node.level_type,
                "parent_id": node.parent_id,
                "path": node.path_cache,
                "enabled": node.enabled,
            }

    @router.patch("/api/org-nodes/{node_id}")
    def update_org_node(
        node_id: int,
        body: OrgNodeUpdateIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            try:
                node = OrgService(session).update_node(
                    node_id,
                    name=body.name,
                    level_type=body.level_type,
                    aliases=body.aliases,
                    sort_order=body.sort_order,
                    parent_id=body.parent_id,
                    move_parent=body.move_parent,
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            session.commit()
            return {
                "id": node.id,
                "code": node.code,
                "name": node.name,
                "level_type": node.level_type,
                "parent_id": node.parent_id,
                "path": node.path_cache,
                "enabled": node.enabled,
                "aliases": list(node.aliases or []),
                "sort_order": node.sort_order,
            }

    @router.delete("/api/org-nodes/{node_id}")
    def delete_org_node(
        node_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            try:
                result = OrgService(session).delete_node(node_id)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            session.commit()
            return result

    @router.delete("/api/scenes/id/{scene_id}")
    def delete_scene_by_id(
        scene_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        """按组织编号删除；编码为空或含特殊字符时仍能删对目标。"""
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            try:
                result = OrgService(session).delete_scene_by_id(scene_id)
            except ValueError as exc:
                raise HTTPException(404 if "不存在" in str(exc) else 400, str(exc)) from exc
            session.commit()
            return result

    @router.delete("/api/scenes/{scene_code}")
    def delete_scene(
        scene_code: str,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            try:
                result = OrgService(session).delete_scene(scene_code)
            except ValueError as exc:
                raise HTTPException(404 if "不存在" in str(exc) else 400, str(exc)) from exc
            session.commit()
            return result

    @router.post("/api/org-nodes/{node_id}/disable")
    def disable_org_node(
        node_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            try:
                node = OrgService(session).disable_node(node_id)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            session.commit()
            return {"id": node.id, "enabled": node.enabled, "name": node.name}

    @router.post("/api/org-nodes/{node_id}/enable")
    def enable_org_node(
        node_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            try:
                node = OrgService(session).enable_node(node_id)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            session.commit()
            return {"id": node.id, "enabled": node.enabled, "name": node.name}

    def _serialize_rule(r) -> dict:
        from duty_engine.rule_source import resolve_rule_source, source_payload

        definition = r.definition or {}
        provenance = definition.get("provenance") if isinstance(definition, dict) else None
        src = resolve_rule_source(
            source=getattr(r, "source", None),
            definition=definition if isinstance(definition, dict) else None,
            provenance=provenance if isinstance(provenance, dict) else None,
        )
        out = {
            "id": r.id,
            "rule_key": r.rule_key,
            "version": r.version,
            "name": r.name,
            "check_type": r.check_type,
            "owner_dept_id": getattr(r, "owner_dept_id", None),
            "scope_level": r.scope_level,
            "scope_dept_ids": list(r.scope_dept_ids or []),
            "scope_all_in_level": r.scope_all_in_level,
            "overrides_parent": bool(getattr(r, "overrides_parent", True)),
            "enabled": r.enabled,
            "definition": definition,
            "created_by": getattr(r, "created_by", "") or "",
            "provenance": provenance if isinstance(provenance, dict) else {},
        }
        out.update(source_payload(src))
        return out

    def _serialize_suggestion(s) -> dict:
        from duty_engine.rule_source import source_payload

        stats = s.support_stats or {}
        definition = s.definition or {}
        display_name = (
            (stats.get("display_name") or "").strip()
            or (definition.get("intent") or "").strip()[:40]
            or s.check_type
        )
        labels = source_payload(s.source)
        return {
            "id": s.id,
            "status": s.status,
            # 库内原始码（knowledge_base / power_list / feedback_flywheel / manual）
            "source": s.source or "",
            "source_canon": labels["source"],
            "source_label": labels["source_label"],
            "source_hint": labels["source_hint"],
            "name": display_name,
            "proposed_rule_key": getattr(s, "proposed_rule_key", "") or "",
            "check_type": s.check_type,
            "proposed_owner_dept_id": getattr(s, "proposed_owner_dept_id", None),
            "proposed_scope_level": s.proposed_scope_level,
            "proposed_scope_dept_ids": list(s.proposed_scope_dept_ids or []),
            "proposed_scope_all_in_level": bool(s.proposed_scope_all_in_level),
            "definition": definition,
            "source_refs": s.source_refs,
            "support_stats": stats,
            "reject_reason": s.reject_reason,
            "accepted_rule_id": s.accepted_rule_id,
            "created_from_feedback_id": s.created_from_feedback_id,
            "created_from_knowledge_id": getattr(s, "created_from_knowledge_id", "") or "",
        }

    @router.get("/api/scenes/{scene_code}/rules")
    def list_rules(
        scene_code: str,
        enabled: bool | None = None,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from common.models import ReviewRule

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            q = session.query(ReviewRule).filter_by(scene_id=scene.id)
            if enabled is not None:
                q = q.filter_by(enabled=enabled)
            rows = q.order_by(ReviewRule.rule_key, ReviewRule.id).all()
            return [_serialize_rule(r) for r in rows]

    def _serialize_check_type(row) -> dict:
        return {
            "id": row.id,
            "code": row.code,
            "label": row.label,
            "hint": row.hint or "",
            "severity_default": row.severity_default or "minor",
            "sort_order": int(row.sort_order or 100),
            "enabled": bool(row.enabled),
            "is_builtin": bool(row.is_builtin),
        }

    @router.get("/api/rule-check-types")
    def list_rule_check_types(
        enabled_only: bool = False,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from common.models import RuleCheckType, ensure_default_rule_check_types

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            ensure_default_rule_check_types(session)
            session.commit()
            q = session.query(RuleCheckType)
            if enabled_only:
                q = q.filter_by(enabled=True)
            rows = list(q.order_by(RuleCheckType.sort_order, RuleCheckType.id).all())
            return [_serialize_check_type(r) for r in rows]

    @router.post("/api/rule-check-types")
    def create_rule_check_type(
        body: RuleCheckTypeIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        import re

        from common.models import RuleCheckType

        code = (body.code or "").strip()
        label = (body.label or "").strip()
        if not code or not label:
            raise HTTPException(422, "编码和名称不能为空")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,62}", code):
            raise HTTPException(422, "编码须为英文开头，仅含字母数字下划线")
        if body.severity_default not in {"major", "minor"}:
            raise HTTPException(422, "默认严重度只能是 major 或 minor")

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            if session.query(RuleCheckType).filter_by(code=code).first():
                raise HTTPException(409, f"编码已存在：{code}")
            row = RuleCheckType(
                code=code,
                label=label,
                hint=(body.hint or "").strip(),
                severity_default=body.severity_default,
                sort_order=int(body.sort_order),
                enabled=bool(body.enabled),
                is_builtin=False,
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return _serialize_check_type(row)

    @router.patch("/api/rule-check-types/{type_id}")
    def patch_rule_check_type(
        type_id: int,
        body: RuleCheckTypePatchIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from common.models import RuleCheckType

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            row = session.get(RuleCheckType, type_id)
            if row is None:
                raise HTTPException(404, "问题类型不存在")
            if body.label is not None:
                label = body.label.strip()
                if not label:
                    raise HTTPException(422, "名称不能为空")
                row.label = label
            if body.hint is not None:
                row.hint = body.hint.strip()
            if body.severity_default is not None:
                if body.severity_default not in {"major", "minor"}:
                    raise HTTPException(422, "默认严重度只能是 major 或 minor")
                row.severity_default = body.severity_default
            if body.sort_order is not None:
                row.sort_order = int(body.sort_order)
            if body.enabled is not None:
                row.enabled = bool(body.enabled)
            session.commit()
            session.refresh(row)
            return _serialize_check_type(row)

    @router.delete("/api/rule-check-types/{type_id}")
    def delete_rule_check_type(
        type_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from common.models import ReviewRule, RuleCheckType, RuleSuggestion

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            row = session.get(RuleCheckType, type_id)
            if row is None:
                raise HTTPException(404, "问题类型不存在")
            used_rules = session.query(ReviewRule).filter_by(check_type=row.code).count()
            used_sugs = session.query(RuleSuggestion).filter_by(check_type=row.code).count()
            if used_rules or used_sugs:
                raise HTTPException(
                    409,
                    f"仍有规则或待审草稿在使用「{row.label}」，请先改掉或失效后再删（也可只停用）",
                )
            session.delete(row)
            session.commit()
            return {"ok": True, "deleted_id": type_id}

    @router.post("/api/scenes/{scene_code}/rules")
    def create_rule(
        scene_code: str,
        body: ReviewRuleIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from common.models import RuleCheckType

        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:write")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            name = (body.name or "").strip() or (body.rule_key or "").strip()
            if not name:
                raise HTTPException(422, "请填写规则名称")
            ctype = (
                session.query(RuleCheckType)
                .filter_by(code=body.check_type, enabled=True)
                .one_or_none()
            )
            if ctype is None:
                raise HTTPException(422, f"未知或已停用的问题类型：{body.check_type}")
            # 覆盖代号默认=名称；始终允许下级覆盖上级，无需手工填
            rule_key = (body.rule_key or "").strip() or name
            from duty_engine.rule_source import SOURCE_MANUAL, attach_provenance

            raw_def = dict(body.definition or {})
            prev_refs = None
            if isinstance(raw_def.get("provenance"), dict):
                prev_refs = raw_def["provenance"].get("source_refs")
            definition = attach_provenance(
                raw_def,
                entry=SOURCE_MANUAL,
                source_refs=list(prev_refs) if prev_refs is not None else None,
                extra={"created_by": user.username},
            )
            try:
                rule = upsert_review_rule(
                    session,
                    scene_id=scene.id,
                    rule_key=rule_key,
                    version=body.version,
                    name=name,
                    check_type=body.check_type,
                    scope_level=body.scope_level,
                    scope_dept_ids=body.scope_dept_ids,
                    scope_all_in_level=body.scope_all_in_level,
                    definition=definition,
                    enabled=body.enabled,
                    owner_dept_id=body.owner_dept_id,
                    overrides_parent=True,
                    created_by=user.username,
                    source=SOURCE_MANUAL,
                )
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            session.commit()
            return _serialize_rule(rule)

    @router.patch("/api/rules/{rule_id}")
    def patch_rule(
        rule_id: int,
        body: ReviewRulePatchIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from common.models import ReviewRule, validate_review_rule_scope
        from org.service import set_review_rule_enabled

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            rule = session.get(ReviewRule, rule_id)
            if rule is None:
                raise HTTPException(404, "rule not found")
            if body.name is not None:
                rule.name = body.name
            if body.owner_dept_id is not None:
                rule.owner_dept_id = body.owner_dept_id
            if body.scope_level is not None:
                rule.scope_level = body.scope_level
            if body.scope_dept_ids is not None:
                rule.scope_dept_ids = list(body.scope_dept_ids)
            if body.scope_all_in_level is not None:
                rule.scope_all_in_level = body.scope_all_in_level
            if body.overrides_parent is not None:
                rule.overrides_parent = body.overrides_parent
            if body.definition is not None:
                rule.definition = body.definition
            try:
                if body.enabled is not None:
                    set_review_rule_enabled(session, rule_id, enabled=body.enabled)
                else:
                    validate_review_rule_scope(
                        scope_level=rule.scope_level,
                        scope_dept_ids=list(rule.scope_dept_ids or []),
                        scope_all_in_level=bool(rule.scope_all_in_level),
                        enabled=bool(rule.enabled),
                        owner_dept_id=rule.owner_dept_id,
                        require_owner=True,
                    )
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            session.commit()
            rule = session.get(ReviewRule, rule_id)
            return _serialize_rule(rule)

    @router.post("/api/scenes/{scene_code}/rules:batch-enable")
    def batch_enable_rules_by_dept(
        scene_code: str,
        body: RulesBatchEnableIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        """按归属部门批量启停正式规则。"""
        from org.service import batch_set_rules_enabled_by_dept

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            try:
                result = batch_set_rules_enabled_by_dept(
                    session,
                    scene_id=scene.id,
                    owner_dept_id=int(body.owner_dept_id),
                    enabled=bool(body.enabled),
                    include_descendants=bool(body.include_descendants),
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            session.commit()
            return result

    @router.post("/api/materials")
    async def upload_material(
        scene_code: Annotated[str, Form()],
        org_node_id: Annotated[int | None, Form()] = None,
        replace: Annotated[bool, Form()] = False,
        file: UploadFile = File(...),
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        """上传职责清单：优先按文件名认部门；没有则按所选归属。同部门再传视为改稿。"""
        # 用原文件名落盘，避免列表里出现 tmpWEKNORA.docx
        original_name = Path(file.filename or "upload.bin").name.replace("\\", "_").replace("/", "_")
        if not original_name.strip():
            original_name = "upload.bin"
        tmp_dir = Path(tempfile.mkdtemp(prefix="duty-upload-"))
        tmp_path = tmp_dir / original_name
        try:
            with tmp_path.open("wb") as tmp:
                shutil.copyfileobj(file.file, tmp)
            with session_factory() as session:
                user = auth_deps(authorization, x_api_key, session, "duty:upload")
                scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
                if scene is None:
                    raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
                svc = IngestService(session, DutyParserDispatcher(), file_store)
                try:
                    resolved_node_id, resolve_notes = svc.resolve_org_node_for_upload(
                        scene=scene,
                        filename=original_name,
                        preferred_org_node_id=org_node_id,
                    )
                    # 同一部门再传覆盖改稿，不同部门会建新卡片
                    material, items, warnings, version_diff = svc.ingest_for_org_node(
                        scene_id=scene.id,
                        scene_code=scene.code,
                        org_node_id=resolved_node_id,
                        path=tmp_path,
                        actor=user.username,
                        replace=True,
                    )
                except ValueError as exc:
                    raise HTTPException(400, str(exc)) from exc
                session.commit()
                return {
                    "id": material.id,
                    "org_node_id": material.org_node_id,
                    "org_path": material.org_path,
                    "department_name": material.department_name,
                    "filename": material.filename,
                    "version": material.version,
                    "status": material.status,
                    "item_count": len(items),
                    "precheck": material.precheck_report,
                    "warnings": list(warnings or []) + list(resolve_notes or []),
                    "resolve_notes": resolve_notes,
                    "version_diff": version_diff,
                }
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    @router.get("/api/materials/{material_id}/precheck")
    def material_precheck(
        material_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from duty_engine.precheck import run_material_precheck

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            report = run_material_precheck(session, material_id)
            if report.get("issues") and any(
                i.get("code") == "material_missing" for i in report["issues"]
            ):
                raise HTTPException(404, "material not found")
            return report

    @router.get("/api/materials/{material_id}/file")
    def material_file(
        material_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        """打开/下载材料原文件（浏览器能预览的直接打开，否则下载）。"""
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            material = session.get(Material, material_id)
            if material is None:
                raise HTTPException(404, "material not found")
            path = Path(material.storage_path or "")
            if not path.is_file():
                raise HTTPException(404, "原文件不存在或已被清理")
            name = Path(material.filename or path.name).name or "material.bin"
            media_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
            # 浏览器对 pdf/图片/文本可直接预览；Office 等通常会走下载
            inline_ok = media_type.startswith(("application/pdf", "image/", "text/"))
            disposition = "inline" if inline_ok else "attachment"
            if any(ord(ch) > 127 for ch in name):
                suffix = Path(name).suffix.lower()
                ascii_name = f"file{suffix}" if suffix else "file"
                cd = f"{disposition}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"
            else:
                safe = name.replace('"', "_").replace("\\", "_")
                cd = f'{disposition}; filename="{safe}"'
            return FileResponse(
                path,
                media_type=media_type,
                filename=name,
                headers={"Content-Disposition": cd, "X-Content-Type-Options": "nosniff"},
            )

    @router.get("/api/scenes/{scene_code}/materials")
    def list_scene_materials(
        scene_code: str,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from common.models import Material
        from sqlalchemy import func

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            rows = (
                session.query(Material)
                .filter_by(scene_id=scene.id)
                .order_by(Material.id.desc())
                .all()
            )
            out = []
            for m in rows:
                item_count = (
                    session.query(func.count(DutyItem.id))
                    .filter_by(material_id=m.id)
                    .scalar()
                    or 0
                )
                pending = (
                    session.query(func.count(DutyItem.id))
                    .filter_by(material_id=m.id, needs_confirm=True)
                    .scalar()
                    or 0
                )
                out.append(
                    {
                        "id": m.id,
                        "filename": m.filename,
                        "version": m.version,
                        "status": m.status,
                        "org_node_id": m.org_node_id,
                        "org_path": m.org_path,
                        "department_name": m.department_name,
                        "item_count": item_count,
                        "pending_confirm": pending,
                        "precheck": m.precheck_report or {},
                    }
                )
            return out

    @router.post("/api/scenes/{scene_code}/materials:ingest-path")
    def ingest_material_path(
        scene_code: str,
        body: MaterialPathIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        path = Path(body.path)
        if not path.is_file():
            raise HTTPException(400, f"文件不存在: {body.path}")
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:upload")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            svc = IngestService(session, DutyParserDispatcher(), file_store)
            try:
                material, items, warnings, version_diff = svc.ingest_for_org_node(
                    scene_id=scene.id,
                    scene_code=scene.code,
                    org_node_id=body.org_node_id,
                    path=path,
                    actor=user.username,
                    replace=body.replace,
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            session.commit()
            return {
                "id": material.id,
                "org_node_id": material.org_node_id,
                "filename": material.filename,
                "version": material.version,
                "status": material.status,
                "item_count": len(items),
                "warnings": warnings,
                "version_diff": version_diff,
                "precheck": material.precheck_report,
            }

    @router.post("/api/scenes/{scene_code}/materials:ingest-sample")
    def ingest_sample_materials(
        scene_code: str,
        body: SampleIngestIn | None = None,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        """按组织树各部门，从同一份样例表拆出入库（联调用）。"""
        body = body or SampleIngestIn()
        path = Path(body.path)
        if not path.is_file():
            # 相对仓库根再试
            alt = Path(__file__).resolve().parents[2] / body.path
            if alt.is_file():
                path = alt
            else:
                raise HTTPException(400, f"样例文件不存在: {body.path}")
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:upload")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            from common.models import OrgNode

            depts = (
                session.query(OrgNode)
                .filter_by(scene_id=scene.id, level_type="department", enabled=True)
                .order_by(OrgNode.sort_order, OrgNode.id)
                .all()
            )
            svc = IngestService(session, DutyParserDispatcher(), file_store)
            created = []
            for node in depts:
                try:
                    material, items, warnings, _ = svc.ingest_for_org_node(
                        scene_id=scene.id,
                        scene_code=scene.code,
                        org_node_id=node.id,
                        path=path,
                        actor=user.username,
                        replace=body.replace,
                    )
                except ValueError:
                    continue
                if not items:
                    continue
                created.append(
                    {
                        "id": material.id,
                        "org_node_id": node.id,
                        "department_name": node.name,
                        "item_count": len(items),
                        "warnings": warnings,
                    }
                )
            session.commit()
            return {"count": len(created), "materials": created}

    @router.get("/api/scenes/{scene_code}/reviews")
    def list_scene_reviews(
        scene_code: str,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from common.models import AuditReview

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            rows = (
                session.query(AuditReview)
                .filter_by(scene_id=scene.id)
                .order_by(AuditReview.id.desc())
                .all()
            )
            return [
                {
                    "id": r.id,
                    "name": r.name,
                    "status": r.status,
                    "material_ids": list(r.material_ids or []),
                    "assignee": r.assignee,
                    "return_note": r.return_note,
                    "coverage_enabled": r.coverage_enabled,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                }
                for r in rows
            ]

    @router.get("/api/reviews/{review_id}")
    def get_review(
        review_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from common.models import AuditReview, Finding
        from sqlalchemy import func

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            review = session.get(AuditReview, review_id)
            if review is None:
                raise HTTPException(404, "review not found")
            scene = session.get(OrgScene, review.scene_id) if review.scene_id else None
            finding_count = (
                session.query(func.count(Finding.id))
                .filter_by(audit_review_id=review_id)
                .scalar()
                or 0
            )
            pending_human = (
                session.query(func.count(Finding.id))
                .filter_by(
                    audit_review_id=review_id, needs_human=True, human_status="pending"
                )
                .scalar()
                or 0
            )
            return {
                "id": review.id,
                "scene_id": review.scene_id,
                "scene_code": scene.code if scene else None,
                "name": review.name,
                "status": review.status,
                "material_ids": list(review.material_ids or []),
                "rules_used": review.rules_used or [],
                "coverage_enabled": review.coverage_enabled,
                "assignee": review.assignee,
                "return_note": review.return_note,
                "pipeline_trace": review.pipeline_trace or [],
                "precheck_summary": review.precheck_summary or {},
                "skipped_stages": review.skipped_stages or [],
                "finding_count": finding_count,
                "pending_human": pending_human,
                "report_manifest_sha256": review.report_manifest_sha256,
            }

    @router.post("/api/reviews")
    def create_review(
        body: ReviewCreateIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from common.models import AuditReview, Material

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            scene = session.query(OrgScene).filter_by(code=body.scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            if len(body.material_ids) < 1:
                raise HTTPException(400, "至少勾选 1 份材料")
            mats = (
                session.query(Material)
                .filter(Material.id.in_(body.material_ids), Material.scene_id == scene.id)
                .all()
            )
            if len(mats) != len(set(body.material_ids)):
                raise HTTPException(400, "部分材料不存在或不属于当前组织结构")
            node_ids = {m.org_node_id for m in mats if m.org_node_id}
            if not node_ids:
                raise HTTPException(400, "材料缺少组织节点归属")
            review = AuditReview(
                scene_id=scene.id,
                name=body.name,
                material_ids=list(body.material_ids),
                status="ready",
            )
            session.add(review)
            session.commit()
            return {
                "id": review.id,
                "name": review.name,
                "status": review.status,
                "material_ids": review.material_ids,
            }

    @router.post("/api/reviews/{review_id}/run")
    def run_review(
        review_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:write")
            try:
                findings = AuditPipeline(session, rule_pack).run_review(
                    review_id, actor=user.username
                )
            except ValueError as exc:
                session.commit()
                raise HTTPException(400, str(exc)) from exc
            session.commit()
            return {
                "review_id": review_id,
                "finding_count": len(findings),
                "findings": [
                    {
                        "id": f.id,
                        "finding_key": f.finding_key,
                        "category": f.category,
                        "matter": f.matter,
                        "summary": f.summary,
                        "severity": f.severity,
                        "confidence": f.confidence,
                        "departments": f.departments,
                    }
                    for f in findings
                ],
            }

    @router.get("/api/reviews/{review_id}/findings")
    def list_review_findings(
        review_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from common.models import Finding

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            rows = (
                session.query(Finding)
                .filter_by(audit_review_id=review_id)
                .order_by(Finding.id)
                .all()
            )
            def _ui(text: str | None) -> str:
                raw = text or ""
                return (
                    raw.replace("WeKnora", "职责审核系统")
                    .replace("WEKNORA", "职责审核系统")
                    .replace("weknora", "职责审核系统")
                    .replace("Xxxx", "职责审核系统")
                    .replace("XXXX", "职责审核系统")
                    .replace("xxxx", "职责审核系统")
                )

            return [
                {
                    "id": f.id,
                    "finding_key": f.finding_key,
                    "category": f.category,
                    "matter": _ui(f.matter),
                    "summary": _ui(f.summary),
                    "severity": f.severity,
                    "confidence": f.confidence,
                    "departments": f.departments,
                    "needs_human": f.needs_human,
                    "human_status": f.human_status,
                    "human_note": _ui(f.human_note or ""),
                    "evidence": f.evidence,
                    "source_kind": f.source_kind,
                    "channels": f.channels or [],
                }
                for f in rows
            ]

    @router.post("/api/scenes/{scene_code}/rule-suggestions:propose")
    def propose_rule_suggestions(
        scene_code: str,
        body: RuleProposeIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from duty_engine.rule_propose import propose_coverage_from_texts

        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:write")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            # 空出处走失败闸门（200 + failed_gate），禁止静默补假出处
            refs = [r for r in list(body.source_refs or []) if (r.get("ref") if isinstance(r, dict) else r)]
            rows = propose_coverage_from_texts(
                session,
                scene_id=scene.id,
                matters=body.matters,
                source_refs=refs,
                scope_level=body.scope_level,
                actor=user.username,
                owner_dept_id=body.owner_dept_id,
            )
            session.commit()
            return {
                "count": len(rows),
                "suggestions": [_serialize_suggestion(s) for s in rows],
            }

    @router.post("/api/scenes/{scene_code}/rule-suggestions")
    def create_manual_rule_suggestion(
        scene_code: str,
        body: ManualRuleSuggestionIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        """手工维护：按完整字段写入待审草稿，不直接生效。"""
        from common.models import OrgNode
        from duty_engine.rule_propose import create_suggestion

        name = (body.name or "").strip()
        check_type = (body.check_type or "").strip()
        intent = (body.intent or "").strip() or name
        decide = (body.decide or "").strip()
        if not name:
            raise HTTPException(400, "请填写规则名称")
        if not check_type:
            raise HTTPException(400, "请选择问题类型")
        if not body.owner_dept_id:
            raise HTTPException(400, "请选择归属部门")
        if not decide:
            raise HTTPException(400, "请填写怎样算违规")

        look = [str(x).strip() for x in (body.look_for or []) if str(x).strip()]
        source_ref = (body.source_ref or "").strip() or "人工维护"
        refs = [{"ref": source_ref, "quote": source_ref}]
        severity = (body.severity or "").strip() or "minor"
        definition = {
            "intent": intent,
            "applies_when": ["材料出现相关职责表述时"],
            "look_for": look or ["主责", "配合"],
            "ask_claims": [
                {"id": "excerpt", "q": "材料中是否出现相关表述？列出原文短句"},
                {"id": "roles", "q": "相关事项的主责/配合分别是谁？"},
            ],
            "pass_example": (body.pass_example or "").strip(),
            "fail_example": (body.fail_example or "").strip(),
            "exceptions": [],
            "decide": decide,
            "severity": severity,
            "evidence_need": (body.evidence_need or "").strip() or "必须引用职责原文短句",
            "detectors": (
                {"vague_patterns": look or ["有关", "相关"]}
                if check_type == "vague"
                else {"coverage_matters": look or [name]}
                if check_type == "coverage"
                else {}
            ),
            "provenance": {"entry": "manual", "source_refs": refs},
        }
        if check_type == "coverage":
            definition["coverage_matters"] = look or [name]

        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:write")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            owner_id = int(body.owner_dept_id)
            node = session.get(OrgNode, owner_id)
            if node is None or node.scene_id != scene.id:
                raise HTTPException(400, "归属部门不属于当前组织")
            sug = create_suggestion(
                session,
                scene_id=scene.id,
                source="manual",
                check_type=check_type,
                proposed_scope_level="department",
                proposed_scope_dept_ids=[owner_id],
                proposed_scope_all_in_level=False,
                definition=definition,
                source_refs=refs,
                support_stats={
                    "proposer": user.username,
                    "display_name": name,
                    "pipeline": "manual-maintain",
                },
                proposed_owner_dept_id=owner_id,
                proposed_rule_key=name,
                created_from_knowledge_id=f"manual:{user.username}",
            )
            session.commit()
            return _serialize_suggestion(sug)

    @router.delete("/api/rule-suggestions/{suggestion_id}")
    def delete_rule_suggestion(
        suggestion_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        """仅允许删除待审状态的规则草稿。"""
        from common.models import RuleSuggestion

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            sug = session.get(RuleSuggestion, suggestion_id)
            if sug is None:
                raise HTTPException(404, "待审规则不存在")
            if sug.status != "pending":
                raise HTTPException(400, "只能删除待审状态的规则")
            session.delete(sug)
            session.commit()
            return {"deleted": True, "id": suggestion_id}

    @router.post("/api/scenes/{scene_code}/rule-suggestions:extract-from-kb")
    def extract_rules_from_kb(
        scene_code: str,
        body: RuleExtractFromKbIn | None = None,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from duty_engine.rule_extract import propose_rules_from_knowledge

        body = body or RuleExtractFromKbIn()
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:write")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            rows = propose_rules_from_knowledge(
                session,
                scene_id=scene.id,
                kb_id=body.kb_id,
                document_id=body.document_id,
                actor=user.username,
            )
            session.commit()
            return {
                "count": len(rows),
                "pending": sum(1 for s in rows if s.status == "pending"),
                "suggestions": [_serialize_suggestion(s) for s in rows],
            }

    @router.get("/api/scenes/{scene_code}/rule-suggestions")
    def list_rule_suggestions(
        scene_code: str,
        status: str | None = None,
        source: str | None = None,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from common.models import RuleSuggestion

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            q = session.query(RuleSuggestion).filter_by(scene_id=scene.id)
            if status:
                q = q.filter_by(status=status)
            if source:
                q = q.filter_by(source=source)
            rows = list(q.order_by(RuleSuggestion.id.desc()).all())
            return [_serialize_suggestion(s) for s in rows]

    @router.post("/api/feedback-events/{event_id}/extract-rule-draft")
    def extract_rule_draft(
        event_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from duty_engine.rule_extract import extract_rule_draft_from_feedback

        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:write")
            try:
                sug = extract_rule_draft_from_feedback(
                    session, feedback_id=event_id, actor=user.username
                )
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            session.commit()
            return _serialize_suggestion(sug)

    @router.post("/api/rule-suggestions/{suggestion_id}/decide")
    def decide_rule_suggestion(
        suggestion_id: int,
        body: RuleSuggestionDecideIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from common.models import FeedbackEvent, RuleSuggestion
        from duty_engine.feedback import decide_flywheel_suggestion
        from duty_engine.rule_propose import decide_suggestion

        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:write")
            sug_row = session.get(RuleSuggestion, suggestion_id)
            if sug_row is None:
                raise HTTPException(404, "suggestion not found")
            try:
                if sug_row.source == "feedback_flywheel":
                    result = decide_flywheel_suggestion(
                        session,
                        suggestion_id,
                        action=body.action,
                        actor=user.username,
                        note=body.note,
                    )
                    sug = session.get(RuleSuggestion, suggestion_id)
                else:
                    sug = decide_suggestion(
                        session,
                        suggestion_id,
                        action=body.action,
                        actor=user.username,
                        note=body.note,
                        patch=body.patch,
                    )
                    result = {
                        "id": sug.id,
                        "status": sug.status,
                        "accepted_rule_id": sug.accepted_rule_id,
                    }
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            fb_action = (
                "accept_suggestion"
                if body.action in {"accept", "edit_accept"}
                else "reject_suggestion"
            )
            session.add(
                FeedbackEvent(
                    scene_id=sug.scene_id,
                    rule_suggestion_id=sug.id,
                    actor=user.username,
                    action=fb_action,
                    reason=body.note or "",
                    learnable=True,
                    promotion_status="recorded",
                )
            )
            session.commit()
            return {
                "id": sug.id,
                "status": sug.status,
                "accepted_rule_id": sug.accepted_rule_id,
                "reject_reason": sug.reject_reason,
                "detail": result,
            }

    @router.post("/api/scenes/{scene_code}/rule-suggestions:batch-decide")
    def batch_decide_rule_suggestions(
        scene_code: str,
        body: RuleSuggestionBatchDecideIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        """按 id 列表批量接受或拒绝待审规则。"""
        from common.models import FeedbackEvent, RuleSuggestion
        from duty_engine.feedback import decide_flywheel_suggestion
        from duty_engine.rule_propose import decide_suggestion

        action = (body.action or "").strip()
        if action not in {"accept", "reject"}:
            raise HTTPException(400, "action 只能是 accept 或 reject")
        ids = [int(x) for x in (body.suggestion_ids or []) if x is not None]
        if not ids:
            raise HTTPException(400, "请选择要处理的待审规则")
        if action == "reject" and not (body.note or "").strip():
            raise HTTPException(400, "批量拒绝必须填写原因")

        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:write")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")

            ok = 0
            failed: list[dict] = []
            for sid in ids:
                sug_row = session.get(RuleSuggestion, sid)
                if sug_row is None or sug_row.scene_id != scene.id:
                    failed.append({"id": sid, "error": "不存在或不属于当前组织"})
                    continue
                try:
                    if sug_row.source == "feedback_flywheel":
                        decide_flywheel_suggestion(
                            session,
                            sid,
                            action=action,
                            actor=user.username,
                            note=body.note,
                        )
                        sug = session.get(RuleSuggestion, sid)
                    else:
                        sug = decide_suggestion(
                            session,
                            sid,
                            action=action,
                            actor=user.username,
                            note=body.note,
                        )
                    fb_action = (
                        "accept_suggestion" if action == "accept" else "reject_suggestion"
                    )
                    session.add(
                        FeedbackEvent(
                            scene_id=scene.id,
                            rule_suggestion_id=sug.id if sug else sid,
                            actor=user.username,
                            action=fb_action,
                            reason=body.note or "",
                            learnable=True,
                            promotion_status="recorded",
                        )
                    )
                    ok += 1
                except ValueError as exc:
                    failed.append({"id": sid, "error": str(exc)})

            session.commit()
            return {
                "action": action,
                "requested": len(ids),
                "ok": ok,
                "failed": failed,
                "failed_count": len(failed),
            }

    @router.get("/api/scenes/{scene_code}/feedback-events")
    def list_feedback(
        scene_code: str,
        learnable_only: bool = False,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from duty_engine.feedback import list_feedback_events

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            rows = list_feedback_events(
                session, scene_id=scene.id, learnable_only=learnable_only
            )
            return [
                {
                    "id": e.id,
                    "action": e.action,
                    "reason": e.reason,
                    "learnable": e.learnable,
                    "promotion_status": e.promotion_status,
                    "finding_id": e.finding_id,
                    "audit_review_id": e.audit_review_id,
                    "created_at": e.created_at.isoformat() if e.created_at else None,
                }
                for e in rows
            ]

    @router.post("/api/scenes/{scene_code}/feedback:promote")
    def promote_feedback(
        scene_code: str,
        body: FeedbackPromoteIn | None = None,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from duty_engine.feedback import promote_feedback_to_suggestions

        body = body or FeedbackPromoteIn()
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            created = promote_feedback_to_suggestions(
                session, scene_id=scene.id, min_count=body.min_count
            )
            session.commit()
            return {
                "count": len(created),
                "suggestion_ids": [s.id for s in created],
                "note": "仅生成待确认建议，未改正式规则",
            }

    @router.post("/api/feedback-events/{event_id}/disable")
    def disable_feedback(
        event_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from duty_engine.feedback import disable_feedback_learning

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            try:
                ev = disable_feedback_learning(session, event_id)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            session.commit()
            return {
                "id": ev.id,
                "learnable": ev.learnable,
                "promotion_status": ev.promotion_status,
            }

    @router.get("/api/scenes/{scene_code}/work-topics")
    def list_work_topics(
        scene_code: str,
        gaps_only: bool = False,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from duty_engine.work_topics import list_gaps, refresh_topic_coverage

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            if gaps_only:
                rows = list_gaps(session, scene.id)
            else:
                rows = refresh_topic_coverage(session, scene.id)
            session.commit()
            return [
                {
                    "id": t.id,
                    "title": t.title,
                    "aliases": t.aliases or [],
                    "status": t.status,
                    "linked_rule_ids": t.linked_rule_ids or [],
                }
                for t in rows
            ]

    @router.post("/api/scenes/{scene_code}/work-topics")
    def create_work_topic(
        scene_code: str,
        body: WorkTopicIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from duty_engine.work_topics import refresh_topic_coverage, upsert_work_topic

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:write")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
            try:
                topic = upsert_work_topic(
                    session,
                    scene_id=scene.id,
                    title=body.title,
                    aliases=body.aliases,
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            refresh_topic_coverage(session, scene.id)
            session.commit()
            return {
                "id": topic.id,
                "title": topic.title,
                "status": topic.status,
                "linked_rule_ids": topic.linked_rule_ids or [],
            }

    # ---- 以下 /batches* 为旧路径，仅兼容保留；新联调请用 materials + reviews ----
    @router.post("/api/scenes/{scene_code}/batches", deprecated=True)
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
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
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

    @router.get("/api/scenes/{scene_code}/batches", deprecated=True)
    def list_batches(
        scene_code: str,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            scene = session.query(OrgScene).filter_by(code=scene_code).one_or_none()
            if scene is None:
                raise HTTPException(404, "未找到组织结构，请先新建或重新选择")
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

    @router.get("/api/batches/{batch_id}", deprecated=True)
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

    @router.post("/api/batches/{batch_id}/ingest-csv", deprecated=True)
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

    @router.post("/api/batches/{batch_id}/ingest-path", deprecated=True)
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

    @router.post("/api/batches/{batch_id}/ingest-file", deprecated=True)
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

    @router.post("/api/batches/{batch_id}/run", deprecated=True)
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

    @router.get("/api/batches/{batch_id}/findings", deprecated=True)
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

    @router.get("/api/batches/{batch_id}/pipeline", deprecated=True)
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

    @router.get("/api/batches/{batch_id}/pending-items", deprecated=True)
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

    @router.post("/api/batches/{batch_id}/assign", deprecated=True)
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

    @router.post("/api/batches/{batch_id}/return", deprecated=True)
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

    @router.post("/api/batches/{batch_id}/change-impact", deprecated=True)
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

    @router.get("/api/batches/{batch_id}/materials", deprecated=True)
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
                    finding_id,
                    body.status,
                    body.note,
                    actor=user.username,
                    expected_version=body.expected_version,
                )
            except ValueError as exc:
                msg = str(exc)
                code = 409 if "版本冲突" in msg else 400
                raise HTTPException(code, msg) from exc
            session.commit()
            return {
                "id": finding.id,
                "human_status": finding.human_status,
                "severity": finding.severity,
                "needs_human": finding.needs_human,
                "decision_version": finding.decision_version,
            }

    @router.post("/api/reviews/{review_id}/assign")
    def assign_review(
        review_id: int,
        body: BatchAssignIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from common.models import AuditReview

        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:write")
            review = session.get(AuditReview, review_id)
            if review is None:
                raise HTTPException(404, "review not found")
            review.assignee = body.assignee
            session.commit()
            return {"id": review.id, "assignee": review.assignee, "actor": user.username}

    @router.post("/api/reviews/{review_id}/return")
    def return_review(
        review_id: int,
        body: BatchReturnIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:decide")
            try:
                review = ReviewService(session).return_review(
                    review_id, body.note, actor=user.username
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            session.commit()
            return {"id": review.id, "status": review.status, "return_note": review.return_note}

    @router.post("/api/reviews/{review_id}/assign-query")
    def review_assign_query(
        review_id: int,
        body: ReviewAssignQueryIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        from common.models import AuditReview
        from duty_engine.assign import query_accountability_for_materials

        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            review = session.get(AuditReview, review_id)
            if review is None:
                raise HTTPException(404, "review not found")
            result = query_accountability_for_materials(
                session,
                material_ids=list(review.material_ids or []),
                keyword=body.keyword,
                audit_review_id=review_id,
            )
            session.commit()
            return result

    @router.post("/api/reviews/{review_id}/finalize")
    def finalize_review(
        review_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        reports_dir = data_dir / "reports"
        with session_factory() as session:
            user = auth_deps(authorization, x_api_key, session, "duty:finalize")
            try:
                ReviewService(session).finalize_review(review_id, actor=user.username)
                built = ReportBuilder(session).build_and_store_review_report(
                    review_id, reports_dir
                )
                review = ReviewService(session).mark_review_finalized(
                    review_id,
                    manifest_sha256=built["manifest_sha256"],
                    actor=user.username,
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            session.commit()
            return {
                "id": review.id,
                "status": review.status,
                "manifest_sha256": review.report_manifest_sha256,
                "markdown_path": built["markdown_path"],
            }

    @router.get("/api/reviews/{review_id}/report")
    def review_report(
        review_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        reports_dir = data_dir / "reports"
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            from common.models import AuditReview, Finding

            review = session.get(AuditReview, review_id)
            if review is None:
                raise HTTPException(404, "review not found")
            pending = (
                session.query(Finding)
                .filter_by(audit_review_id=review_id, human_status="pending")
                .count()
            )
            if review.status != "finalized" or not review.report_manifest_sha256:
                # 未定稿也可预览，但标明还不能当正式报告下载
                md = ReportBuilder(session).build_review_markdown(review_id)
                return {
                    "markdown": md,
                    "finalized": False,
                    "verified": False,
                    "pending_human": pending,
                    "can_generate": pending == 0,
                }
            verify = ReportBuilder(session).verify_review_report(review_id, reports_dir)
            if not verify["ok"]:
                raise HTTPException(409, "报告校验失败，禁止当作成功下载")
            md_path = Path(verify["markdown_path"])
            return {
                "markdown": md_path.read_text(encoding="utf-8"),
                "finalized": True,
                "verified": True,
                "pending_human": 0,
                "can_generate": False,
                "manifest_sha256": review.report_manifest_sha256,
            }

    @router.get("/api/reviews/{review_id}/report.md")
    def download_review_report_md(
        review_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        """下载已生成的 Markdown 报告。"""
        from fastapi.responses import Response

        reports_dir = data_dir / "reports"
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            from common.models import AuditReview

            review = session.get(AuditReview, review_id)
            if review is None:
                raise HTTPException(404, "review not found")
            if review.status != "finalized" or not review.report_manifest_sha256:
                raise HTTPException(400, "请先生成报告后再下载")
            verify = ReportBuilder(session).verify_review_report(review_id, reports_dir)
            if not verify.get("ok"):
                raise HTTPException(409, "报告校验失败，禁止下载")
            md_path = Path(verify["markdown_path"])
            data = md_path.read_bytes()
            filename = f"internal-report-{review_id}.md"
            return Response(
                content=data,
                media_type="text/markdown; charset=utf-8",
                headers={
                    "Content-Disposition": f'attachment; filename="{filename}"',
                },
            )

    @router.get("/api/reviews/{review_id}/report.docx")
    def download_review_report_docx(
        review_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        """下载已生成的 Word 报告。"""
        from fastapi.responses import Response
        from report.docx_export import markdown_to_docx_bytes

        reports_dir = data_dir / "reports"
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            from common.models import AuditReview

            review = session.get(AuditReview, review_id)
            if review is None:
                raise HTTPException(404, "review not found")
            if review.status != "finalized" or not review.report_manifest_sha256:
                raise HTTPException(400, "请先生成报告后再下载")
            verify = ReportBuilder(session).verify_review_report(review_id, reports_dir)
            if not verify.get("ok"):
                raise HTTPException(409, "报告校验失败，禁止下载")
            md = Path(verify["markdown_path"]).read_text(encoding="utf-8")
            data = markdown_to_docx_bytes(md, title=f"内部审核报告 #{review_id}")
            filename = f"internal-report-{review_id}.docx"
            return Response(
                content=data,
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                headers={
                    "Content-Disposition": f'attachment; filename="{filename}"',
                },
            )

    @router.post("/api/reviews/{review_id}/report:verify")
    def verify_review_report(
        review_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        reports_dir = data_dir / "reports"
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            try:
                return ReportBuilder(session).verify_review_report(review_id, reports_dir)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.post("/api/batches/{batch_id}/finalize", deprecated=True)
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

    @router.get("/api/batches/{batch_id}/report.md", deprecated=True)
    def report_md(
        batch_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            auth_deps(authorization, x_api_key, session, "duty:read")
            return {"markdown": ReportBuilder(session).build_markdown(batch_id)}

    @router.post("/api/batches/{batch_id}/assign-query", deprecated=True)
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
