"""PRD 首期治理能力：评测、规则包、审计、插件、框架版本、报告导出增强。"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from auth.service import AuthService
from common.platform_models import User
from eval.service import EvalService
from framework.versions import FrameworkVersionStore
from plugins.registry import list_apps, list_material_types, list_ocr_adapters
from report.builder import ReportBuilder
from report.docx_export import markdown_to_docx_bytes
from rules_gov.service import RulePackGov

router = APIRouter(tags=["platform-governance"])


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


class ActivateRuleIn(BaseModel):
    file: str


class RollbackIn(BaseModel):
    snapshot_file: str


def mount_platform_routes(app, session_factory, root: Path, framework_config: Path) -> None:
    rules_dir = root / "rules"

    @router.get("/api/nav")
    def nav(
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            return {
                "modules": [
                    {"id": "knowledge", "label": "知识库"},
                    {"id": "ingest", "label": "解析入库"},
                    {
                        "id": "dutyAudit",
                        "label": "职责审核",
                        "children": [
                            {"id": "dutyScenes", "label": "组织名录", "page": "scenes"},
                            {"id": "dutyBatches", "label": "材料与联审", "page": "batches"},
                            {"id": "dutyWorkbench", "label": "审核工作台", "page": "workbench"},
                            {"id": "dutyReports", "label": "报告中心", "page": "reports"},
                            {"id": "dutyAssign", "label": "难定责查询", "page": "assign"},
                            {"id": "dutyImprove", "label": "规则与经验", "page": "improve"},
                            {"id": "rules", "label": "规则治理"},
                            {"id": "eval", "label": "金标评测"},
                        ],
                    },
                    {"id": "auditLog", "label": "权限审计"},
                    {"id": "chat", "label": "混合检索"},
                    {"id": "agent", "label": "Agent"},
                    {"id": "settings", "label": "API Key"},
                ],
                "user": {"username": user.username, "role": user.role},
                "scopes": sorted(AuthService(session).effective_scopes(user, scopes)),
                "plugins": {"apps": list_apps(), "material_types": list_material_types()},
                "ragbase_api": "/api/v1",
            }

    @router.get("/api/plugins")
    def plugins(
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            _require(session, user, "duty:read", scopes)
            return {
                "apps": list_apps(),
                "material_types": list_material_types(),
                "ocr_adapters": list_ocr_adapters(),
            }

    @router.post("/api/eval/army-gold")
    def eval_army(
        framework_mounted: bool = False,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            _require(session, user, "duty:write", scopes)
            result = EvalService(session, root).run_army_gold(
                framework_mounted=framework_mounted, actor=user.username
            )
            session.commit()
            return result

    @router.get("/api/rules/packs")
    def rule_packs(
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            _require(session, user, "duty:read", scopes)
            return RulePackGov(session, rules_dir).list_packs()

    @router.get("/api/rules/packs/active")
    def rule_active(
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            _require(session, user, "duty:read", scopes)
            gov = RulePackGov(session, rules_dir)
            return gov.get_pack()

    @router.post("/api/rules/packs/activate")
    def rule_activate(
        body: ActivateRuleIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            _require(session, user, "duty:finalize", scopes)
            try:
                result = RulePackGov(session, rules_dir).activate(body.file, actor=user.username)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            session.commit()
            return result

    @router.get("/api/framework/snapshots")
    def fw_snapshots(
        scene_code: str = "army-military-region",
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            _require(session, user, "duty:read", scopes)
            return FrameworkVersionStore(session, framework_config).list_snapshots(scene_code)

    @router.post("/api/framework/rollback")
    def fw_rollback(
        body: RollbackIn,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            _require(session, user, "duty:finalize", scopes)
            try:
                result = FrameworkVersionStore(session, framework_config).rollback(
                    body.snapshot_file, actor=user.username
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            session.commit()
            return result

    @router.get("/api/batches/{batch_id}/report.docx")
    def report_docx(
        batch_id: int,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ):
        with session_factory() as session:
            user, scopes = _current_user(session, authorization, x_api_key)
            _require(session, user, "duty:read", scopes)
            md = ReportBuilder(session).build_markdown(batch_id)
            data = markdown_to_docx_bytes(md, title=f"内部审核报告-{batch_id}")
            from common.models import AuditEvent

            session.add(
                AuditEvent(
                    batch_id=batch_id,
                    actor=user.username,
                    action="report_export_docx",
                    detail={"batch_id": batch_id},
                )
            )
            session.commit()
            return Response(
                content=data,
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                headers={
                    "Content-Disposition": f'attachment; filename="internal-report-{batch_id}.docx"'
                },
            )

    app.include_router(router)
