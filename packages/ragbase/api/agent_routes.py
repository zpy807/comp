"""Agent CRUD / 工具目录 / HITL prompts。

对话 SSE 仍由 page_flow 的 agent-chat / knowledge-chat 驱动；
本模块提供 /agents* 与 /agent/prompts。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException

from ragbase.agent.checkpoint import get_checkpoint_store, reset_checkpoints_for_tests
from ragbase.agent.errors import ConfigError
from ragbase.agent.hitl import get_prompt_store, reset_prompts_for_tests
from ragbase.agent.resume_scheduler import schedule_resume
from ragbase.agent.stream_queue import reset_resume_hub_for_tests
from ragbase.services.custom_agent import CustomAgentService

_PENDING = get_prompt_store()
_SESSION_FACTORY = None
_FILES_ROOT = None
_MESSAGES_REF: dict | None = None


def get_pending_store():
    return _PENDING


def bind_resume_runtime(*, session_factory, files_root=None, messages_by_session=None) -> None:
    """page_flow 挂载时注入，供 HITL 续跑重建引擎。"""
    global _SESSION_FACTORY, _FILES_ROOT, _MESSAGES_REF
    _SESSION_FACTORY = session_factory
    _FILES_ROOT = files_root
    _MESSAGES_REF = messages_by_session


def _ok(data=None, **extra):
    body = {"success": True}
    if data is not None:
        body["data"] = data
    body.update(extra)
    return body


def _try_resume(pending_id: str, resolution: dict[str, Any]) -> bool:
    return schedule_resume(
        pending_id=pending_id,
        resolution=resolution,
        session_factory=_SESSION_FACTORY,
        files_root=_FILES_ROOT,
        messages_by_session=_MESSAGES_REF,
    )


def mount_agent_routes(app, session_factory) -> None:
    global _SESSION_FACTORY
    _SESSION_FACTORY = session_factory
    router = APIRouter(prefix="/api/v1", tags=["ragbase-agent"])

    def _svc(session) -> CustomAgentService:
        return CustomAgentService(session)

    @router.get("/agents/placeholders")
    def agent_placeholders():
        with session_factory() as session:
            return _ok(_svc(session).Placeholders())

    @router.get("/agents/type-presets")
    def agent_type_presets():
        with session_factory() as session:
            return _ok(_svc(session).TypePresets())

    @router.get("/agents/tools")
    def agents_tools():
        with session_factory() as session:
            return _ok(_svc(session).ToolsCatalog())

    @router.get("/agents")
    def list_agents(creator: str | None = None):
        from ragbase.services.model import register_memory_agent

        with session_factory() as session:
            rows = _svc(session).List()
            if creator == "mine":
                rows = [
                    r
                    for r in rows
                    if r.get("is_builtin")
                    or (r.get("created_by") or "") in ("user-local-admin", "admin", "")
                ]
            elif creator == "others":
                rows = [
                    r
                    for r in rows
                    if r.get("is_builtin")
                    or (r.get("created_by") or "") not in ("user-local-admin", "admin", "")
                ]
            for r in rows:
                if not r.get("is_builtin"):
                    register_memory_agent(r)
            return _ok(rows, disabled_own_agent_ids=[])

    @router.post("/agents")
    def create_agent(body: dict = Body(default_factory=dict)):
        from ragbase.services.model import register_memory_agent

        with session_factory() as session:
            try:
                row = _svc(session).Create(body)
                session.commit()
                register_memory_agent(row)
                return _ok(row)
            except ConfigError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.get("/agents/{agent_id}")
    def get_agent(agent_id: str):
        with session_factory() as session:
            try:
                return _ok(_svc(session).Get(agent_id))
            except KeyError as exc:
                raise HTTPException(404, str(exc)) from exc

    @router.put("/agents/{agent_id}")
    def update_agent(agent_id: str, body: dict = Body(default_factory=dict)):
        from ragbase.services.model import register_memory_agent

        with session_factory() as session:
            try:
                row = _svc(session).Update(agent_id, body)
                if not agent_id.startswith("builtin-"):
                    session.commit()
                    register_memory_agent(row)
                return _ok(row)
            except KeyError as exc:
                raise HTTPException(404, str(exc)) from exc
            except ConfigError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.patch("/agents/{agent_id}")
    def patch_agent(agent_id: str, body: dict = Body(default_factory=dict)):
        return update_agent(agent_id, body)

    @router.delete("/agents/{agent_id}")
    def delete_agent(agent_id: str):
        from ragbase.services.model import unregister_memory_agent

        with session_factory() as session:
            try:
                row = _svc(session).Delete(agent_id)
                session.commit()
                unregister_memory_agent(agent_id)
                return _ok(row)
            except KeyError as exc:
                raise HTTPException(404, str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.post("/agents/{agent_id}/copy")
    def copy_agent(agent_id: str):
        from ragbase.services.model import register_memory_agent

        with session_factory() as session:
            try:
                row = _svc(session).Copy(agent_id)
                session.commit()
                register_memory_agent(row)
                return _ok(row)
            except KeyError as exc:
                raise HTTPException(404, str(exc)) from exc
            except ConfigError as exc:
                raise HTTPException(400, str(exc)) from exc

    @router.get("/agents/{agent_id}/suggested-questions")
    def suggested_questions(agent_id: str):
        with session_factory() as session:
            return _ok(_svc(session).SuggestedQuestions(agent_id))

    @router.post("/agent/prompts/{prompt_id}")
    def resolve_prompt(prompt_id: str, body: dict = Body(default_factory=dict)):
        response = dict(body.get("response") or body)
        # 自动化审批：pending 不在内存仓时，落到自动化 prompt 表
        try:
            row = get_pending_store().resolve(
                prompt_id,
                kind=str(body.get("kind") or "ask_user"),
                response=response,
            )
        except KeyError:
            with session_factory() as session:
                from ragbase.services.automation import AutomationError, AutomationService

                approved = bool(
                    body.get("approved")
                    if "approved" in body
                    else body.get("approve")
                    if "approve" in body
                    else str(response.get("decision") or "").lower() in {"approve", "approved", "yes", "true"}
                )
                try:
                    data = AutomationService(session).AnswerPrompt(prompt_id, approved=approved)
                    session.commit()
                    return {"success": True, "data": data, "resumed": True}
                except AutomationError as exc:
                    raise HTTPException(exc.status, str(exc)) from exc

        snap = get_checkpoint_store().get(prompt_id)
        if snap is None:
            return {"success": True, "data": row, "resumed": False}

        resumed = _try_resume(
            prompt_id,
            {
                "kind": str(body.get("kind") or row.get("kind") or "ask_user"),
                "response": response,
            },
        )
        return {"success": True, "data": row, "resumed": bool(resumed)}

    @router.post("/agent/tool-approvals/{pending_id}")
    def resolve_tool_approval(pending_id: str, body: dict = Body(default_factory=dict)):
        store = get_pending_store()
        response = {
            "decision": body.get("decision"),
            "reason": body.get("reason"),
            "modified_args": body.get("modified_args"),
        }
        try:
            row = store.resolve(
                pending_id,
                kind="tool_approval",
                response=response,
            )
        except KeyError as exc:
            raise HTTPException(404, "pending action not found") from exc

        # 同步 DB pending（无快照时仍可确认落库）
        with session_factory() as session:
            from ragbase.services.agent import AgentService

            decision = str(body.get("decision") or "")
            try:
                if decision == "approve":
                    AgentService(session).Confirm(pending_id, "user")
                else:
                    AgentService(session).Reject(
                        pending_id, "user", note=str(body.get("reason") or "")
                    )
                session.commit()
            except ValueError:
                pass

        snap = get_checkpoint_store().get(pending_id)
        if snap is None:
            return {"success": True, "data": row, "resumed": False}

        resumed = _try_resume(
            pending_id,
            {"kind": "tool_approval", **response},
        )
        return {"success": True, "data": row, "resumed": bool(resumed)}

    @router.get("/agent/prompts")
    def list_prompts():
        return _ok(get_pending_store().list_pending())

    @router.get("/agent/grants")
    def list_grants(session_id: str = ""):
        _ = session_id
        return _ok([])

    @router.delete("/agent/grants/{grant_id}")
    def revoke_grant(grant_id: str):
        with session_factory() as session:
            from ragbase.services.automation import AutomationError, AutomationService

            try:
                AutomationService(session).RevokeGrant(grant_id)
                session.commit()
                return {"success": True}
            except AutomationError as exc:
                raise HTTPException(exc.status, str(exc)) from exc

    @router.get("/agents/{agent_id}/im-channels")
    def im_channels(agent_id: str):
        _ = agent_id
        return _ok([])

    @router.get("/agents/{agent_id}/shares")
    def agent_shares(agent_id: str):
        _ = agent_id
        return _ok([])

    @router.get("/agents/{agent_id}/embed-channels")
    def embed_channels(agent_id: str):
        _ = agent_id
        return _ok([])

    app.include_router(router)


__all__ = [
    "mount_agent_routes",
    "get_pending_store",
    "reset_prompts_for_tests",
    "reset_checkpoints_for_tests",
    "reset_resume_hub_for_tests",
    "bind_resume_runtime",
]
