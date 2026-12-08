"""自动化与站内通知路由（对齐 Go RegisterAutomationRoutes）。"""

from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException, Query

from ragbase.services.automation import AutomationError, AutomationService, start_automation_scheduler


def _ok(data=None, **extra):
    body = {"success": True, "data": data}
    body.update(extra)
    return body


def _svc(session) -> AutomationService:
    return AutomationService(session)


def _raise(exc: Exception) -> None:
    if isinstance(exc, AutomationError):
        raise HTTPException(exc.status, str(exc)) from exc
    if isinstance(exc, ValueError):
        raise HTTPException(400, str(exc)) from exc
    raise HTTPException(500, str(exc)) from exc


def mount_automation_routes(app, session_factory, *, start_scheduler: bool = True) -> None:
    router = APIRouter(prefix="/api/v1", tags=["automations"])

    @router.get("/automations")
    def list_automations():
        with session_factory() as session:
            return _ok(_svc(session).List())

    @router.post("/automations", status_code=201)
    def create_automation(body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            try:
                data = _svc(session).Create(body or {})
                session.commit()
                return _ok(data)
            except Exception as exc:
                _raise(exc)

    @router.post("/automations/validate-trigger")
    def validate_trigger(body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            try:
                trigger = (body or {}).get("trigger") or body or {}
                times = _svc(session).ValidateTrigger(trigger, 3)
                return _ok({"next_runs": times})
            except Exception as exc:
                _raise(exc)

    @router.get("/automations/by-session/{session_id}")
    def by_session(session_id: str):
        with session_factory() as session:
            try:
                return _ok(_svc(session).FindBySession(session_id))
            except Exception as exc:
                _raise(exc)

    @router.get("/automations/{automation_id}")
    def get_automation(automation_id: str):
        with session_factory() as session:
            try:
                return _ok(_svc(session).Get(automation_id))
            except Exception as exc:
                _raise(exc)

    @router.put("/automations/{automation_id}")
    def update_automation(automation_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            try:
                data = _svc(session).Update(automation_id, body or {})
                session.commit()
                return _ok(data)
            except Exception as exc:
                _raise(exc)

    @router.delete("/automations/{automation_id}")
    def delete_automation(automation_id: str):
        with session_factory() as session:
            try:
                _svc(session).Delete(automation_id)
                session.commit()
                return {"success": True}
            except Exception as exc:
                _raise(exc)

    @router.post("/automations/{automation_id}/pause")
    def pause_automation(automation_id: str):
        with session_factory() as session:
            try:
                data = _svc(session).Pause(automation_id)
                session.commit()
                return _ok(data)
            except Exception as exc:
                _raise(exc)

    @router.post("/automations/{automation_id}/resume")
    def resume_automation(automation_id: str):
        with session_factory() as session:
            try:
                data = _svc(session).Resume(automation_id)
                session.commit()
                return _ok(data)
            except Exception as exc:
                _raise(exc)

    @router.post("/automations/{automation_id}/run")
    def run_now(automation_id: str):
        with session_factory() as session:
            try:
                data = _svc(session).RunNow(automation_id)
                session.commit()
                return _ok(data)
            except Exception as exc:
                _raise(exc)

    @router.get("/automations/{automation_id}/runs")
    def list_runs(
        automation_id: str,
        page: int = Query(default=1),
        page_size: int = Query(default=20),
    ):
        with session_factory() as session:
            try:
                data, total = _svc(session).ListRuns(automation_id, page=page, page_size=page_size)
                return _ok(data, total=total)
            except Exception as exc:
                _raise(exc)

    @router.get("/automations/{automation_id}/grants")
    def list_grants(automation_id: str):
        with session_factory() as session:
            try:
                return _ok(_svc(session).ListGrants(automation_id))
            except Exception as exc:
                _raise(exc)

    @router.get("/automations/{automation_id}/grant-candidates")
    def grant_candidates(automation_id: str):
        with session_factory() as session:
            try:
                return _ok(_svc(session).GrantCandidates(automation_id))
            except Exception as exc:
                _raise(exc)

    @router.post("/automations/{automation_id}/grants")
    def add_grant(automation_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            try:
                prompt_id = str((body or {}).get("prompt_id") or "")
                if not prompt_id:
                    raise AutomationError("prompt_id is required")
                data = _svc(session).AddGrant(automation_id, prompt_id)
                session.commit()
                return _ok(data)
            except Exception as exc:
                _raise(exc)

    @router.get("/automation-runs/{run_id}")
    def get_run(run_id: str):
        with session_factory() as session:
            try:
                return _ok(_svc(session).GetRun(run_id))
            except Exception as exc:
                _raise(exc)

    @router.post("/automation-runs/{run_id}/cancel")
    def cancel_run(run_id: str):
        with session_factory() as session:
            try:
                data = _svc(session).CancelRun(run_id)
                session.commit()
                return _ok(data)
            except Exception as exc:
                _raise(exc)

    @router.post("/automations/scheduler/tick")
    def scheduler_tick():
        """联调：手动推进一拍调度。"""
        with session_factory() as session:
            data = _svc(session).Tick()
            session.commit()
            return _ok(data)

    @router.post("/agent/prompts/{prompt_id}")
    def answer_prompt(prompt_id: str, body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            try:
                approved = bool((body or {}).get("approved", (body or {}).get("approve", False)))
                data = _svc(session).AnswerPrompt(prompt_id, approved=approved)
                session.commit()
                return _ok(data)
            except Exception as exc:
                _raise(exc)

    @router.delete("/agent/grants/{grant_id}")
    def revoke_grant(grant_id: str):
        with session_factory() as session:
            try:
                _svc(session).RevokeGrant(grant_id)
                session.commit()
                return {"success": True}
            except Exception as exc:
                _raise(exc)

    @router.get("/notifications")
    def list_notifications(limit: int = 20, cursor: str = ""):
        with session_factory() as session:
            return _ok(_svc(session).ListNotifications(limit=limit, cursor=cursor))

    @router.post("/notifications/read")
    def mark_read(body: dict = Body(default_factory=dict)):
        with session_factory() as session:
            _svc(session).MarkNotificationsRead(list((body or {}).get("ids") or []))
            session.commit()
            return {"success": True}

    @router.delete("/notifications/read")
    def clear_read():
        with session_factory() as session:
            _svc(session).ClearReadNotifications()
            session.commit()
            return {"success": True}

    app.include_router(router)
    if start_scheduler:
        try:
            start_automation_scheduler(session_factory)
        except Exception:  # noqa: BLE001
            pass
