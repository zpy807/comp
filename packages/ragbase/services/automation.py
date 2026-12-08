"""自动化服务：任务 CRUD、调度、执行、通知与长期授权。"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from common.models import _utcnow
from ragbase.automation.instruction import RunNote, RunQuery, RunVars
from ragbase.automation.trigger import DefaultMinInterval, InvalidTrigger, parse_trigger
from ragbase.services.util import new_id
from ragbase.store.db import (
    RagbaseAutomation,
    RagbaseAutomationGrant,
    RagbaseAutomationPrompt,
    RagbaseAutomationRun,
    RagbaseMessage,
    RagbaseNotification,
    RagbaseSession,
)
from ragbase.types.automation import (
    ACCESS_AUTO_WRITE,
    ACCESS_CONFIRM,
    ACCESS_READ_ONLY,
    ACTIVE_RUN_STATUSES,
    DEFAULT_APPROVAL_TIMEOUT_MIN,
    DEFAULT_MAX_DURATION_MIN,
    FAILURES_BEFORE_PAUSE,
    MAX_APPROVAL_TIMEOUT_MIN,
    MAX_DURATION_MIN,
    MAX_INSTRUCTION_LEN,
    MAX_NAME_LEN,
    MAX_PER_TENANT,
    MIN_APPROVAL_TIMEOUT_MIN,
    NOTIF_AWAITING,
    NOTIF_FAILED,
    NOTIF_PAUSED,
    NOTIF_SUCCEEDED,
    POLICY_QUEUE,
    POLICY_RUN_ONCE,
    POLICY_SKIP,
    RETENTION,
    RUN_AWAITING_APPROVAL,
    RUN_CANCELLED,
    RUN_FAILED,
    RUN_MANUAL,
    RUN_MISFIRE,
    RUN_NEEDS_ATTENTION,
    RUN_QUEUED,
    RUN_RUNNING,
    RUN_SCHEDULE,
    RUN_SKIPPED,
    RUN_SUCCEEDED,
    SESSION_KIND_AUTOMATION,
    SESSION_PER_RUN,
    SESSION_PERSISTENT,
    TRIGGER_ONCE,
    default_limits,
    is_run_active,
    normalize_trigger,
)

logger = logging.getLogger(__name__)


class AutomationError(Exception):
    def __init__(self, message: str, *, status: int = 400):
        super().__init__(message)
        self.status = status


class AutomationService:
    def __init__(
        self,
        session: Session,
        *,
        tenant_id: int = 1,
        user_id: str = "user-local-admin",
        instance_id: str | None = None,
    ):
        self.session = session
        self.tenant_id = tenant_id
        self.user_id = user_id or "user-local-admin"
        self.instance_id = instance_id or new_id()
        self.max_per_tenant = MAX_PER_TENANT
        self.retention = RETENTION
        self.min_interval = DefaultMinInterval
        self.failures_before_pause = FAILURES_BEFORE_PAUSE
        self.default_max_duration = timedelta(minutes=DEFAULT_MAX_DURATION_MIN)

    # ------------------------------------------------------------------ list/get
    def List(self) -> list[dict]:
        rows = (
            self.session.query(RagbaseAutomation)
            .filter_by(tenant_id=self.tenant_id, owner_user_id=self.user_id)
            .filter(RagbaseAutomation.deleted_at.is_(None))
            .order_by(RagbaseAutomation.updated_at.desc())
            .limit(self.max_per_tenant)
            .all()
        )
        out = [self._auto_dict(r) for r in rows]
        self._populate_active(out)
        return out

    def Get(self, automation_id: str) -> dict:
        row = self._load(automation_id)
        data = self._auto_dict(row)
        self._populate_active([data])
        return data

    def FindBySession(self, session_id: str) -> dict:
        run = (
            self.session.query(RagbaseAutomationRun)
            .filter_by(tenant_id=self.tenant_id, session_id=session_id)
            .order_by(RagbaseAutomationRun.created_at.desc())
            .first()
        )
        if run is None:
            # persistent session
            row = (
                self.session.query(RagbaseAutomation)
                .filter_by(
                    tenant_id=self.tenant_id,
                    owner_user_id=self.user_id,
                    persistent_session_id=session_id,
                )
                .filter(RagbaseAutomation.deleted_at.is_(None))
                .first()
            )
            if row is None:
                raise AutomationError("automation not found", status=404)
            return self.Get(row.id)
        auto = self._load(run.automation_id)
        if auto.owner_user_id != self.user_id:
            raise AutomationError("automation not found", status=404)
        return self.Get(auto.id)

    # ------------------------------------------------------------------ mutate
    def Create(self, body: dict[str, Any]) -> dict:
        count = (
            self.session.query(RagbaseAutomation)
            .filter_by(tenant_id=self.tenant_id)
            .filter(RagbaseAutomation.deleted_at.is_(None))
            .count()
        )
        if count >= self.max_per_tenant:
            raise AutomationError(f"a workspace can have at most {self.max_per_tenant} automations")

        now = _utcnow()
        row = RagbaseAutomation(
            id=new_id(),
            tenant_id=self.tenant_id,
            owner_user_id=self.user_id,
            enabled=True,
            limits=default_limits(),
            created_at=now,
            updated_at=now,
        )
        self._apply_patch(row, body or {}, creating=True)
        sched = self._validate(row)
        if row.enabled:
            nxt = sched.next(now.replace(tzinfo=timezone.utc) if now.tzinfo is None else now)
            row.next_run_at = nxt.replace(tzinfo=None) if nxt else None
        self.session.add(row)
        self.session.flush()
        return self._auto_dict(row)

    def Update(self, automation_id: str, body: dict[str, Any]) -> dict:
        row = self._load(automation_id)
        before = dict(row.trigger_config or {})
        was_enabled = bool(row.enabled)
        self._apply_patch(row, body or {}, creating=False)
        enable = bool(row.enabled) and not was_enabled
        sched = self._validate(row)
        now = _utcnow()
        trigger_changed = dict(row.trigger_config or {}) != before
        if not row.enabled:
            row.next_run_at = None
        elif enable or row.next_run_at is None or trigger_changed:
            nxt = sched.next(now.replace(tzinfo=timezone.utc) if now.tzinfo is None else now)
            row.next_run_at = nxt.replace(tzinfo=None) if nxt else None
        if enable:
            row.paused_reason = ""
            row.consecutive_failures = 0
        row.version = int(row.version or 0) + 1
        row.updated_at = now
        self.session.flush()
        return self._auto_dict(row)

    def Pause(self, automation_id: str) -> dict:
        row = self._load(automation_id)
        if not row.enabled:
            return self._auto_dict(row)
        row.enabled = False
        row.next_run_at = None
        row.version = int(row.version or 0) + 1
        row.updated_at = _utcnow()
        self.session.flush()
        return self._auto_dict(row)

    def Resume(self, automation_id: str) -> dict:
        return self.Update(automation_id, {"enabled": True})

    def Delete(self, automation_id: str) -> None:
        row = self._load(automation_id)
        active = (
            self.session.query(RagbaseAutomationRun)
            .filter_by(automation_id=row.id)
            .filter(RagbaseAutomationRun.status.in_(list(ACTIVE_RUN_STATUSES)))
            .all()
        )
        for run in active:
            self._cancel_run(run, "the automation was deleted")
        self.session.query(RagbaseAutomationGrant).filter_by(automation_id=row.id).delete(
            synchronize_session=False
        )
        self.session.query(RagbaseAutomationPrompt).filter_by(automation_id=row.id).delete(
            synchronize_session=False
        )
        self.session.query(RagbaseAutomationRun).filter_by(automation_id=row.id).filter(
            ~RagbaseAutomationRun.status.in_([RUN_RUNNING, RUN_AWAITING_APPROVAL])
        ).delete(synchronize_session=False)
        row.deleted_at = _utcnow()
        row.enabled = False
        row.next_run_at = None
        row.updated_at = _utcnow()
        self.session.flush()

    def ValidateTrigger(self, trigger: dict[str, Any], n: int = 3) -> list[str]:
        try:
            sched = parse_trigger(trigger)
            now = datetime.now(timezone.utc)
            sched.check_interval(now, self.min_interval)
            times = sched.upcoming(now, n)
            return [t.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") for t in times]
        except InvalidTrigger as exc:
            raise AutomationError(str(exc)) from exc

    # ------------------------------------------------------------------ runs
    def RunNow(self, automation_id: str) -> dict:
        row = self._load(automation_id)
        if self._has_live_run(row.id):
            raise AutomationError(
                "a run of this automation is already queued or in progress", status=409
            )
        now = _utcnow()
        run = RagbaseAutomationRun(
            id=new_id(),
            automation_id=row.id,
            tenant_id=self.tenant_id,
            scheduled_at=now,
            trigger_kind=RUN_MANUAL,
            status=RUN_QUEUED,
            created_at=now,
            updated_at=now,
        )
        self.session.add(run)
        self.session.flush()
        # 同步执行（无独立 worker 时的联调路径）；调度器也会扫 queued
        self.ExecuteRun(run.id)
        self.session.refresh(run)
        return self._run_dict(run)

    def ListRuns(self, automation_id: str, *, page: int = 1, page_size: int = 20) -> tuple[list[dict], int]:
        self._load(automation_id)
        page = max(1, page)
        page_size = 20 if page_size <= 0 or page_size > 100 else page_size
        q = self.session.query(RagbaseAutomationRun).filter_by(automation_id=automation_id)
        total = q.count()
        rows = (
            q.order_by(RagbaseAutomationRun.scheduled_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
            .all()
        )
        return [self._run_dict(r) for r in rows], total

    def GetRun(self, run_id: str) -> dict:
        run = self._load_run(run_id)
        return self._run_dict(run)

    def CancelRun(self, run_id: str) -> dict:
        run = self._load_run(run_id)
        if run.status in (RUN_SUCCEEDED, RUN_FAILED, RUN_CANCELLED, RUN_SKIPPED, RUN_NEEDS_ATTENTION):
            return self._run_dict(run)
        self._cancel_run(run, "cancelled by owner")
        self.session.flush()
        return self._run_dict(run)

    # ------------------------------------------------------------------ grants
    def ListGrants(self, automation_id: str) -> list[dict]:
        self._load(automation_id)
        rows = (
            self.session.query(RagbaseAutomationGrant)
            .filter_by(automation_id=automation_id, tenant_id=self.tenant_id)
            .order_by(RagbaseAutomationGrant.created_at.desc())
            .all()
        )
        return [
            {
                "id": r.id,
                "grant_key": r.grant_key,
                "label": r.label,
                "risk": r.risk,
                "prompt_id": r.prompt_id,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "last_used_at": r.last_used_at.isoformat() if r.last_used_at else None,
                "lapse": r.lapse or "",
            }
            for r in rows
        ]

    def GrantCandidates(self, automation_id: str) -> list[dict]:
        self._load(automation_id)
        rows = (
            self.session.query(RagbaseAutomationPrompt)
            .filter_by(automation_id=automation_id, status="approved")
            .order_by(RagbaseAutomationPrompt.asked_at.desc())
            .limit(50)
            .all()
        )
        existing = {
            g.prompt_id
            for g in self.session.query(RagbaseAutomationGrant).filter_by(automation_id=automation_id).all()
        }
        out = []
        for r in rows:
            if r.id in existing:
                continue
            out.append(
                {
                    "prompt_id": r.id,
                    "grant_key": r.grant_key,
                    "label": r.label,
                    "risk": r.risk,
                    "tool": r.tool,
                    "asked_at": r.asked_at.isoformat() if r.asked_at else None,
                }
            )
        return out

    def AddGrant(self, automation_id: str, prompt_id: str) -> dict:
        self._load(automation_id)
        prompt = self.session.get(RagbaseAutomationPrompt, prompt_id)
        if prompt is None or prompt.automation_id != automation_id:
            raise AutomationError("prompt not found", status=404)
        if prompt.status != "approved":
            raise AutomationError("only approved prompts can become standing grants")
        existing = (
            self.session.query(RagbaseAutomationGrant)
            .filter_by(automation_id=automation_id, grant_key=prompt.grant_key)
            .first()
        )
        if existing:
            return {
                "id": existing.id,
                "grant_key": existing.grant_key,
                "label": existing.label,
                "risk": existing.risk,
                "prompt_id": existing.prompt_id,
                "created_at": existing.created_at.isoformat() if existing.created_at else None,
                "last_used_at": None,
                "lapse": "",
            }
        row = RagbaseAutomationGrant(
            id=new_id(),
            tenant_id=self.tenant_id,
            automation_id=automation_id,
            owner_user_id=self.user_id,
            grant_key=prompt.grant_key,
            label=prompt.label,
            risk=prompt.risk,
            prompt_id=prompt.id,
            tool=prompt.tool,
            created_at=_utcnow(),
        )
        self.session.add(row)
        self.session.flush()
        return {
            "id": row.id,
            "grant_key": row.grant_key,
            "label": row.label,
            "risk": row.risk,
            "prompt_id": row.prompt_id,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "last_used_at": None,
            "lapse": "",
        }

    def RevokeGrant(self, grant_id: str) -> None:
        row = self.session.get(RagbaseAutomationGrant, grant_id)
        if row is None or row.tenant_id != self.tenant_id or row.owner_user_id != self.user_id:
            raise AutomationError("grant not found", status=404)
        self.session.delete(row)
        self.session.flush()

    def AnswerPrompt(self, prompt_id: str, *, approved: bool) -> dict:
        prompt = self.session.get(RagbaseAutomationPrompt, prompt_id)
        if prompt is None or prompt.tenant_id != self.tenant_id:
            raise AutomationError("prompt not found", status=404)
        if prompt.status != "pending":
            raise AutomationError("prompt already answered")
        prompt.status = "approved" if approved else "rejected"
        prompt.answered_at = _utcnow()
        run = self.session.get(RagbaseAutomationRun, prompt.run_id)
        if run and run.status == RUN_AWAITING_APPROVAL:
            if approved:
                run.resume = True
                run.status = RUN_QUEUED
                run.updated_at = _utcnow()
                self.session.flush()
                self.ExecuteRun(run.id)
            else:
                run.status = RUN_FAILED
                run.error = "approval rejected"
                run.finished_at = _utcnow()
                run.updated_at = _utcnow()
                self._after_run_finished(run)
        self.session.flush()
        return {"id": prompt.id, "status": prompt.status}

    # ------------------------------------------------------------------ scheduler / execute
    def ClaimDue(self, *, limit: int = 8) -> list[str]:
        """扫到期任务并入队；返回新入队的 run id。"""
        now = _utcnow()
        due = (
            self.session.query(RagbaseAutomation)
            .filter_by(tenant_id=self.tenant_id, enabled=True)
            .filter(RagbaseAutomation.deleted_at.is_(None))
            .filter(RagbaseAutomation.next_run_at.isnot(None))
            .filter(RagbaseAutomation.next_run_at <= now)
            .order_by(RagbaseAutomation.next_run_at.asc())
            .limit(limit)
            .all()
        )
        created: list[str] = []
        for auto in due:
            live = self._has_live_run(auto.id)
            if live:
                if auto.overlap_policy == POLICY_SKIP:
                    # 推进 next，跳过本槽
                    self._advance_next(auto, now)
                    continue
                # queue：仍创建 queued，但不立即执行
            scheduled_at = auto.next_run_at or now
            # 去重：同 automation + scheduled_at + schedule
            exists = (
                self.session.query(RagbaseAutomationRun)
                .filter_by(
                    automation_id=auto.id,
                    trigger_kind=RUN_SCHEDULE,
                    scheduled_at=scheduled_at,
                )
                .first()
            )
            if exists is None:
                run = RagbaseAutomationRun(
                    id=new_id(),
                    automation_id=auto.id,
                    tenant_id=auto.tenant_id,
                    scheduled_at=scheduled_at,
                    trigger_kind=RUN_SCHEDULE,
                    status=RUN_QUEUED,
                    created_at=now,
                    updated_at=now,
                )
                self.session.add(run)
                self.session.flush()
                created.append(run.id)
            self._advance_next(auto, scheduled_at)
            # misfire：若 next 远落后于 now 且 policy=run_once，额外补一次
            if auto.misfire_policy == POLICY_RUN_ONCE and auto.next_run_at and auto.next_run_at < now - timedelta(minutes=1):
                miss = RagbaseAutomationRun(
                    id=new_id(),
                    automation_id=auto.id,
                    tenant_id=auto.tenant_id,
                    scheduled_at=now,
                    trigger_kind=RUN_MISFIRE,
                    status=RUN_QUEUED,
                    created_at=now,
                    updated_at=now,
                )
                self.session.add(miss)
                self.session.flush()
                created.append(miss.id)
                self._advance_next(auto, now)
        self.session.flush()
        return created

    def ExecuteQueued(self, *, limit: int = 4) -> int:
        rows = (
            self.session.query(RagbaseAutomationRun)
            .filter_by(tenant_id=self.tenant_id, status=RUN_QUEUED)
            .order_by(RagbaseAutomationRun.created_at.asc())
            .limit(limit)
            .all()
        )
        n = 0
        for run in rows:
            self.ExecuteRun(run.id)
            n += 1
        return n

    def ExecuteRun(self, run_id: str) -> dict:
        run = self.session.get(RagbaseAutomationRun, run_id)
        if run is None:
            raise AutomationError("run not found", status=404)
        if run.cancel_requested and run.status in (RUN_QUEUED, RUN_RUNNING, RUN_AWAITING_APPROVAL):
            self._cancel_run(run, "cancelled by owner")
            return self._run_dict(run)
        if run.status not in (RUN_QUEUED, RUN_AWAITING_APPROVAL) and not (
            run.status == RUN_RUNNING and run.resume
        ):
            if run.status == RUN_RUNNING:
                return self._run_dict(run)
            return self._run_dict(run)

        auto = self.session.get(RagbaseAutomation, run.automation_id)
        if auto is None or auto.deleted_at is not None:
            run.status = RUN_FAILED
            run.error = "automation missing"
            run.finished_at = _utcnow()
            self.session.flush()
            return self._run_dict(run)

        now = _utcnow()
        run.status = RUN_RUNNING
        run.owner_instance = self.instance_id
        run.lease_until = now + timedelta(minutes=2)
        if not run.started_at:
            run.started_at = now
        run.updated_at = now
        self.session.flush()

        # 超时检查
        max_min = int((auto.limits or {}).get("max_duration_minutes") or 0) or DEFAULT_MAX_DURATION_MIN
        max_min = min(max_min, MAX_DURATION_MIN)
        spent = int(run.execution_duration_ms or 0)
        if spent > max_min * 60 * 1000:
            run.status = RUN_FAILED
            run.error = f"the run took longer than {max_min} minutes"
            run.finished_at = now
            self._after_run_finished(run)
            return self._run_dict(run)

        try:
            answer = self._run_agent(auto, run)
            # confirm 模式且指令含「修改/删除/写入」且无授权时，先挂起审批
            if (
                auto.access_level == ACCESS_CONFIRM
                and self._looks_like_write(auto.instruction)
                and not run.resume
                and not self._has_standing_grant(auto.id)
            ):
                prompt = RagbaseAutomationPrompt(
                    id=new_id(),
                    tenant_id=self.tenant_id,
                    automation_id=auto.id,
                    run_id=run.id,
                    tool="automation.write",
                    grant_key=f"automation.write:{auto.id}",
                    label=f"允许「{auto.name}」执行写操作",
                    risk="write",
                    status="pending",
                    detail={"instruction": auto.instruction[:500]},
                    asked_at=now,
                )
                self.session.add(prompt)
                run.status = RUN_AWAITING_APPROVAL
                run.pending_prompt_id = prompt.id
                run.answer = answer
                run.updated_at = _utcnow()
                self._notify(
                    auto,
                    NOTIF_AWAITING,
                    title=f"自动化待审批：{auto.name}",
                    body="有一项写操作等待你确认",
                    source_id=run.id,
                    link=f"/automation/{auto.id}?run={run.id}",
                )
                self.session.flush()
                return self._run_dict(run)

            run.answer = answer
            run.status = RUN_SUCCEEDED
            run.finished_at = _utcnow()
            run.execution_duration_ms = spent + 50
            run.pending_prompt_id = ""
            run.resume = False
            self._ensure_run_session(auto, run, answer)
            self._after_run_finished(run)
        except Exception as exc:  # noqa: BLE001
            logger.exception("automation run failed")
            run.status = RUN_FAILED
            run.error = str(exc)
            run.finished_at = _utcnow()
            self._after_run_finished(run)
        self.session.flush()
        return self._run_dict(run)

    def Tick(self) -> dict[str, int]:
        """调度一拍：认领到期 + 执行排队。"""
        claimed = self.ClaimDue()
        # 审批超时
        self._expire_approvals()
        # 租约过期 → needs_attention
        self._expire_leases()
        executed = self.ExecuteQueued()
        return {"claimed": len(claimed), "executed": executed}

    # ------------------------------------------------------------------ notifications
    def ListNotifications(self, *, limit: int = 20, cursor: str = "") -> dict:
        limit = max(1, min(50, limit))
        q = (
            self.session.query(RagbaseNotification)
            .filter_by(tenant_id=self.tenant_id, user_id=self.user_id)
            .order_by(RagbaseNotification.created_at.desc())
        )
        rows = q.limit(limit + 1).all()
        has_more = len(rows) > limit
        rows = rows[:limit]
        items = [self._notif_dict(r) for r in rows]
        pending = [
            {
                "id": i["id"],
                "title": i["title"],
                "kind": i["kind"],
                "link": i["link"],
                "created_at": i["created_at"],
            }
            for i in items
            if i["kind"] == NOTIF_AWAITING and not i["read_at"]
        ]
        unread = (
            self.session.query(RagbaseNotification)
            .filter_by(tenant_id=self.tenant_id, user_id=self.user_id)
            .filter(RagbaseNotification.read_at.is_(None))
            .count()
        )
        read_count = (
            self.session.query(RagbaseNotification)
            .filter_by(tenant_id=self.tenant_id, user_id=self.user_id)
            .filter(RagbaseNotification.read_at.isnot(None))
            .count()
        )
        next_cursor = items[-1]["id"] if has_more and items else ""
        _ = cursor
        return {
            "items": items,
            "pending": pending,
            "unread": unread,
            "read_count": read_count,
            "next_cursor": next_cursor,
        }

    def MarkNotificationsRead(self, ids: list[str] | None = None) -> None:
        q = self.session.query(RagbaseNotification).filter_by(
            tenant_id=self.tenant_id, user_id=self.user_id
        ).filter(RagbaseNotification.read_at.is_(None))
        if ids:
            q = q.filter(RagbaseNotification.id.in_(ids))
        now = _utcnow()
        for row in q.all():
            row.read_at = now
        self.session.flush()

    def ClearReadNotifications(self) -> None:
        self.session.query(RagbaseNotification).filter_by(
            tenant_id=self.tenant_id, user_id=self.user_id
        ).filter(RagbaseNotification.read_at.isnot(None)).delete(synchronize_session=False)
        self.session.flush()

    # ------------------------------------------------------------------ internals
    def _apply_patch(self, row: RagbaseAutomation, body: dict[str, Any], *, creating: bool) -> None:
        if creating or "name" in body:
            row.name = str(body.get("name") or row.name or "").strip()
        if creating or "description" in body:
            row.description = str(body.get("description") or "")
        if creating or "model_id" in body:
            row.model_id = str(body.get("model_id") or "")
        if creating or "instruction" in body:
            row.instruction = str(body.get("instruction") or row.instruction or "")
        if creating or "trigger" in body:
            row.trigger_config = normalize_trigger(body.get("trigger") or row.trigger_config)
        if creating or "session_mode" in body:
            mode = str(body.get("session_mode") or row.session_mode or SESSION_PER_RUN)
            row.session_mode = mode
        if creating or "carry_last_result" in body:
            if "carry_last_result" in body:
                row.carry_last_result = bool(body.get("carry_last_result"))
        if creating or "misfire_policy" in body:
            row.misfire_policy = str(body.get("misfire_policy") or row.misfire_policy or POLICY_SKIP)
        if creating or "overlap_policy" in body:
            row.overlap_policy = str(body.get("overlap_policy") or row.overlap_policy or POLICY_SKIP)
        if creating or "access_level" in body:
            row.access_level = str(body.get("access_level") or row.access_level or ACCESS_CONFIRM)
        if creating or "approval_timeout_minutes" in body:
            if "approval_timeout_minutes" in body or creating:
                v = body.get("approval_timeout_minutes")
                row.approval_timeout_minutes = int(v) if v not in (None, 0, "") else (
                    row.approval_timeout_minutes or DEFAULT_APPROVAL_TIMEOUT_MIN
                )
        if creating or "limits" in body:
            lim = body.get("limits") if "limits" in body else (row.limits or {})
            row.limits = {"max_duration_minutes": int((lim or {}).get("max_duration_minutes") or 0)}
        if creating or "notify_on_success" in body:
            if "notify_on_success" in body:
                row.notify_on_success = bool(body.get("notify_on_success"))
        if "enabled" in body:
            row.enabled = bool(body.get("enabled"))

    def _validate(self, row: RagbaseAutomation):
        if not row.name or len(row.name) > MAX_NAME_LEN:
            raise AutomationError("name is required, at most 100 characters")
        if not row.instruction or len(row.instruction) > MAX_INSTRUCTION_LEN:
            raise AutomationError(
                f"instruction is required, at most {MAX_INSTRUCTION_LEN} characters"
            )
        try:
            sched = parse_trigger(row.trigger_config)
        except InvalidTrigger as exc:
            raise AutomationError(str(exc)) from exc
        row.trigger_config = sched.trigger
        now = datetime.now(timezone.utc)
        try:
            sched.check_interval(now, self.min_interval)
        except InvalidTrigger as exc:
            raise AutomationError(str(exc)) from exc
        if row.enabled and sched.next(now) is None:
            raise AutomationError("the trigger never fires again")
        if row.session_mode not in (SESSION_PER_RUN, SESSION_PERSISTENT, ""):
            raise AutomationError("session_mode must be per_run or persistent")
        if not row.session_mode:
            row.session_mode = SESSION_PER_RUN
        if row.misfire_policy not in (POLICY_SKIP, POLICY_RUN_ONCE, ""):
            raise AutomationError("misfire_policy must be skip or run_once")
        if not row.misfire_policy:
            row.misfire_policy = POLICY_SKIP
        if row.overlap_policy not in (POLICY_SKIP, POLICY_QUEUE, ""):
            raise AutomationError("overlap_policy must be skip or queue")
        if not row.overlap_policy:
            row.overlap_policy = POLICY_SKIP
        if row.access_level not in (ACCESS_READ_ONLY, ACCESS_CONFIRM, ACCESS_AUTO_WRITE, ""):
            raise AutomationError("access_level must be read_only, confirm or auto_write")
        if not row.access_level:
            row.access_level = ACCESS_CONFIRM
        if not row.approval_timeout_minutes:
            row.approval_timeout_minutes = DEFAULT_APPROVAL_TIMEOUT_MIN
        if (
            row.approval_timeout_minutes < MIN_APPROVAL_TIMEOUT_MIN
            or row.approval_timeout_minutes > MAX_APPROVAL_TIMEOUT_MIN
        ):
            raise AutomationError(
                f"approval_timeout_minutes must be between {MIN_APPROVAL_TIMEOUT_MIN} and {MAX_APPROVAL_TIMEOUT_MIN}"
            )
        m = int((row.limits or {}).get("max_duration_minutes") or 0)
        if m < 0 or m > MAX_DURATION_MIN:
            raise AutomationError(f"limits.max_duration_minutes must be at most {MAX_DURATION_MIN}")
        return sched

    def _advance_next(self, auto: RagbaseAutomation, after: datetime) -> None:
        try:
            sched = parse_trigger(auto.trigger_config)
        except InvalidTrigger:
            auto.enabled = False
            auto.next_run_at = None
            auto.paused_reason = "invalid trigger"
            return
        base = after if after.tzinfo else after.replace(tzinfo=timezone.utc)
        nxt = sched.next(base)
        if auto.trigger_config.get("type") == TRIGGER_ONCE:
            auto.enabled = False
            auto.next_run_at = None
        else:
            auto.next_run_at = nxt.replace(tzinfo=None) if nxt else None
            if nxt is None:
                auto.enabled = False
        auto.updated_at = _utcnow()
        auto.version = int(auto.version or 0) + 1

    def _run_agent(self, auto: RagbaseAutomation, run: RagbaseAutomationRun) -> str:
        last_result = ""
        if auto.carry_last_result:
            prev = (
                self.session.query(RagbaseAutomationRun)
                .filter_by(automation_id=auto.id, status=RUN_SUCCEEDED)
                .order_by(RagbaseAutomationRun.finished_at.desc())
                .first()
            )
            if prev:
                last_result = prev.answer or ""
        try:
            loc = parse_trigger(auto.trigger_config).location
        except InvalidTrigger:
            loc = timezone.utc
        vars_ = RunVars(
            now=datetime.now(timezone.utc),
            last_run_at=auto.last_run_at.replace(tzinfo=timezone.utc) if auto.last_run_at else None,
            last_success_at=auto.last_success_at.replace(tzinfo=timezone.utc)
            if auto.last_success_at
            else None,
            run_id=run.id,
            automation_name=auto.name,
            location=loc,
        )
        query = RunQuery(auto.instruction, vars_, last_result)
        note = RunNote(auto.name, run.scheduled_at.replace(tzinfo=timezone.utc), loc)
        # Scope A：无强制依赖外部模型；产出可复现的执行摘要
        return (
            f"[automation:{auto.name}]\n{note}\n\n"
            f"Executed instruction:\n{query}\n\n"
            f"Result: completed at {datetime.now(timezone.utc).isoformat()}"
        )

    def _after_run_finished(self, run: RagbaseAutomationRun) -> None:
        auto = self.session.get(RagbaseAutomation, run.automation_id)
        if auto is None:
            return
        auto.last_run_at = run.finished_at or _utcnow()
        auto.last_run_status = run.status
        auto.updated_at = _utcnow()
        if run.status == RUN_SUCCEEDED:
            auto.last_success_at = auto.last_run_at
            auto.consecutive_failures = 0
            if auto.notify_on_success:
                self._notify(
                    auto,
                    NOTIF_SUCCEEDED,
                    title=f"自动化成功：{auto.name}",
                    body=(run.answer or "")[:200],
                    source_id=run.id,
                    link=f"/automation/{auto.id}?run={run.id}",
                )
        elif run.status == RUN_FAILED:
            auto.consecutive_failures = int(auto.consecutive_failures or 0) + 1
            self._notify(
                auto,
                NOTIF_FAILED,
                title=f"自动化失败：{auto.name}",
                body=run.error or "failed",
                source_id=run.id,
                link=f"/automation/{auto.id}?run={run.id}",
            )
            if auto.consecutive_failures >= self.failures_before_pause and auto.enabled:
                auto.enabled = False
                auto.next_run_at = None
                auto.paused_reason = f"paused after {auto.consecutive_failures} consecutive failures"
                self._notify(
                    auto,
                    NOTIF_PAUSED,
                    title=f"自动化已暂停：{auto.name}",
                    body=auto.paused_reason,
                    source_id=auto.id,
                    link=f"/automation/{auto.id}",
                )
        self._prune_runs(auto.id)
        self.session.flush()

    def _prune_runs(self, automation_id: str) -> None:
        rows = (
            self.session.query(RagbaseAutomationRun)
            .filter_by(automation_id=automation_id)
            .order_by(RagbaseAutomationRun.created_at.desc())
            .all()
        )
        for old in rows[self.retention :]:
            if old.status not in (RUN_RUNNING, RUN_AWAITING_APPROVAL):
                self.session.delete(old)

    def _notify(
        self,
        auto: RagbaseAutomation,
        kind: str,
        *,
        title: str,
        body: str,
        source_id: str,
        link: str,
    ) -> None:
        self.session.add(
            RagbaseNotification(
                id=new_id(),
                tenant_id=auto.tenant_id,
                user_id=auto.owner_user_id,
                kind=kind,
                title=title,
                body=body,
                link=link,
                source_type="automation_run" if kind != NOTIF_PAUSED else "automation",
                source_id=source_id,
                created_at=_utcnow(),
            )
        )

    def _expire_approvals(self) -> None:
        now = _utcnow()
        waiting = (
            self.session.query(RagbaseAutomationRun)
            .filter_by(tenant_id=self.tenant_id, status=RUN_AWAITING_APPROVAL)
            .all()
        )
        for run in waiting:
            auto = self.session.get(RagbaseAutomation, run.automation_id)
            if auto is None:
                continue
            timeout = timedelta(minutes=int(auto.approval_timeout_minutes or DEFAULT_APPROVAL_TIMEOUT_MIN))
            started = run.updated_at or run.started_at or run.created_at
            if started and now - started > timeout:
                run.status = RUN_FAILED
                run.error = "approval timed out"
                run.finished_at = now
                if run.pending_prompt_id:
                    prompt = self.session.get(RagbaseAutomationPrompt, run.pending_prompt_id)
                    if prompt and prompt.status == "pending":
                        prompt.status = "expired"
                        prompt.answered_at = now
                self._after_run_finished(run)

    def _expire_leases(self) -> None:
        now = _utcnow()
        rows = (
            self.session.query(RagbaseAutomationRun)
            .filter_by(tenant_id=self.tenant_id, status=RUN_RUNNING)
            .filter(RagbaseAutomationRun.lease_until.isnot(None))
            .filter(RagbaseAutomationRun.lease_until < now)
            .all()
        )
        for run in rows:
            run.status = RUN_NEEDS_ATTENTION
            run.error = "executor lost lease; result uncertain"
            run.finished_at = now
            self._after_run_finished(run)

    def _has_live_run(self, automation_id: str) -> bool:
        return (
            self.session.query(RagbaseAutomationRun)
            .filter_by(automation_id=automation_id)
            .filter(RagbaseAutomationRun.status.in_(list(ACTIVE_RUN_STATUSES)))
            .count()
            > 0
        )

    def _has_standing_grant(self, automation_id: str) -> bool:
        return (
            self.session.query(RagbaseAutomationGrant)
            .filter_by(automation_id=automation_id, grant_key=f"automation.write:{automation_id}")
            .filter(RagbaseAutomationGrant.lapse == "")
            .count()
            > 0
        )

    def _looks_like_write(self, instruction: str) -> bool:
        text = (instruction or "").lower()
        keys = ("修改", "删除", "写入", "更新", "创建文档", "delete", "write", "update", "modify")
        return any(k in text for k in keys)

    def _ensure_run_session(self, auto: RagbaseAutomation, run: RagbaseAutomationRun, answer: str) -> None:
        """为运行落自动化会话与一轮问答（普通列表不展示）。"""
        now = _utcnow()
        if auto.session_mode == SESSION_PERSISTENT and auto.persistent_session_id:
            sid = auto.persistent_session_id
        elif run.session_id:
            sid = run.session_id
        else:
            sid = new_id()
        run.session_id = sid
        if auto.session_mode == SESSION_PERSISTENT and not auto.persistent_session_id:
            auto.persistent_session_id = sid

        sess = self.session.get(RagbaseSession, sid)
        if sess is None:
            self.session.add(
                RagbaseSession(
                    id=sid,
                    tenant_id=auto.tenant_id,
                    user_id=auto.owner_user_id,
                    title=f"[自动化] {auto.name}",
                    kind=SESSION_KIND_AUTOMATION,
                    source="web",
                    created_at=now,
                    updated_at=now,
                )
            )
        else:
            sess.kind = SESSION_KIND_AUTOMATION
            sess.updated_at = now

        if not run.user_message_id:
            run.user_message_id = new_id()
        if not run.assistant_message_id:
            run.assistant_message_id = new_id()

        if self.session.get(RagbaseMessage, run.user_message_id) is None:
            self.session.add(
                RagbaseMessage(
                    id=run.user_message_id,
                    session_id=sid,
                    role="user",
                    content=auto.instruction[:4000],
                    is_completed=True,
                    created_at=now,
                    updated_at=now,
                )
            )
        if self.session.get(RagbaseMessage, run.assistant_message_id) is None:
            self.session.add(
                RagbaseMessage(
                    id=run.assistant_message_id,
                    session_id=sid,
                    role="assistant",
                    content=answer or "",
                    is_completed=True,
                    created_at=now,
                    updated_at=now,
                )
            )

    def _cancel_run(self, run: RagbaseAutomationRun, reason: str) -> None:
        if run.status in (RUN_RUNNING, RUN_AWAITING_APPROVAL):
            run.cancel_requested = True
        run.status = RUN_CANCELLED
        run.error = reason
        run.finished_at = _utcnow()
        run.updated_at = run.finished_at
        if run.pending_prompt_id:
            prompt = self.session.get(RagbaseAutomationPrompt, run.pending_prompt_id)
            if prompt and prompt.status == "pending":
                prompt.status = "failed"
                prompt.answered_at = run.finished_at

    def _populate_active(self, autos: list[dict]) -> None:
        if not autos:
            return
        ids = [a["id"] for a in autos]
        rows = (
            self.session.query(RagbaseAutomationRun)
            .filter(RagbaseAutomationRun.automation_id.in_(ids))
            .filter(RagbaseAutomationRun.status.in_(list(ACTIVE_RUN_STATUSES)))
            .all()
        )
        by = {r.automation_id: r.status for r in rows}
        for a in autos:
            st = by.get(a["id"], "")
            a["active_run_status"] = st if st in (RUN_QUEUED, RUN_RUNNING, RUN_AWAITING_APPROVAL) else ""

    def _load(self, automation_id: str) -> RagbaseAutomation:
        row = self.session.get(RagbaseAutomation, automation_id)
        if (
            row is None
            or row.deleted_at is not None
            or row.tenant_id != self.tenant_id
            or row.owner_user_id != self.user_id
        ):
            raise AutomationError("automation not found", status=404)
        return row

    def _load_run(self, run_id: str) -> RagbaseAutomationRun:
        run = self.session.get(RagbaseAutomationRun, run_id)
        if run is None or run.tenant_id != self.tenant_id:
            raise AutomationError("run not found", status=404)
        auto = self.session.get(RagbaseAutomation, run.automation_id)
        if auto is None or auto.owner_user_id != self.user_id:
            raise AutomationError("run not found", status=404)
        return run

    def _auto_dict(self, row: RagbaseAutomation) -> dict[str, Any]:
        return {
            "id": row.id,
            "name": row.name,
            "description": row.description or "",
            "enabled": bool(row.enabled),
            "model_id": row.model_id or "",
            "instruction": row.instruction or "",
            "trigger": dict(row.trigger_config or {}),
            "session_mode": row.session_mode or SESSION_PER_RUN,
            "persistent_session_id": row.persistent_session_id or "",
            "carry_last_result": bool(row.carry_last_result),
            "misfire_policy": row.misfire_policy or POLICY_SKIP,
            "overlap_policy": row.overlap_policy or POLICY_SKIP,
            "access_level": row.access_level or ACCESS_CONFIRM,
            "approval_timeout_minutes": int(row.approval_timeout_minutes or DEFAULT_APPROVAL_TIMEOUT_MIN),
            "limits": dict(row.limits or default_limits()),
            "notify_on_success": bool(row.notify_on_success),
            "next_run_at": row.next_run_at.isoformat() if row.next_run_at else None,
            "last_run_at": row.last_run_at.isoformat() if row.last_run_at else None,
            "last_success_at": row.last_success_at.isoformat() if row.last_success_at else None,
            "last_run_status": row.last_run_status or "",
            "active_run_status": "",
            "consecutive_failures": int(row.consecutive_failures or 0),
            "paused_reason": row.paused_reason or "",
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    def _run_dict(self, row: RagbaseAutomationRun) -> dict[str, Any]:
        return {
            "id": row.id,
            "automation_id": row.automation_id,
            "scheduled_at": row.scheduled_at.isoformat() if row.scheduled_at else None,
            "trigger_kind": row.trigger_kind,
            "status": row.status,
            "session_id": row.session_id or "",
            "user_message_id": row.user_message_id or "",
            "assistant_message_id": row.assistant_message_id or "",
            "pending_prompt_id": row.pending_prompt_id or "",
            "cancel_requested": bool(row.cancel_requested),
            "answer": row.answer or "",
            "error": row.error or "",
            "started_at": row.started_at.isoformat() if row.started_at else None,
            "finished_at": row.finished_at.isoformat() if row.finished_at else None,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }

    def _notif_dict(self, row: RagbaseNotification) -> dict[str, Any]:
        return {
            "id": row.id,
            "kind": row.kind,
            "title": row.title,
            "body": row.body,
            "link": row.link,
            "source_type": row.source_type,
            "source_id": row.source_id,
            "read_at": row.read_at.isoformat() if row.read_at else None,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }


# ---------------------------------------------------------------------------
# 后台调度线程（进程内）
# ---------------------------------------------------------------------------

_scheduler_lock = threading.Lock()
_scheduler_started = False


def start_automation_scheduler(session_factory, *, tick_sec: float = 15.0) -> None:
    global _scheduler_started
    with _scheduler_lock:
        if _scheduler_started:
            return
        _scheduler_started = True

    def _loop() -> None:
        while True:
            try:
                with session_factory() as session:
                    svc = AutomationService(session)
                    # 扫所有租户到期任务：本实现默认 tenant=1
                    svc.Tick()
                    session.commit()
            except Exception:  # noqa: BLE001
                logger.exception("automation scheduler tick failed")
            time.sleep(tick_sec)

    t = threading.Thread(target=_loop, name="automation-scheduler", daemon=True)
    t.start()
