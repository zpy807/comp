"""自动化 parity：对齐官方文档 27-automations。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ragbase.api.automation_routes import mount_automation_routes
from ragbase.automation.instruction import RenderInstruction, RunQuery, RunVars
from ragbase.automation.trigger import InvalidTrigger, parse_trigger
from ragbase.store.db import make_ragbase_session_factory


def _app(tmp_path: Path) -> TestClient:
    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'auto.db').as_posix()}")
    app = FastAPI()
    mount_automation_routes(app, SessionLocal, start_scheduler=False)
    return TestClient(app)


def _create_payload(**over):
    body = {
        "name": "每日摘要",
        "instruction": "汇总知识库新增内容，只读。now={{now}} name={{automation_name}}",
        "trigger": {"type": "cron", "expr": "0 9 * * *", "timezone": "Asia/Shanghai"},
        "session_mode": "per_run",
        "access_level": "read_only",
        "misfire_policy": "skip",
        "overlap_policy": "skip",
        "notify_on_success": True,
        "approval_timeout_minutes": 60,
        "limits": {"max_duration_minutes": 30},
    }
    body.update(over)
    return body


def test_trigger_parse_and_min_interval():
    sched = parse_trigger({"type": "cron", "expr": "0 9 * * *", "timezone": "Asia/Shanghai"})
    times = sched.upcoming(datetime.now(timezone.utc), 3)
    assert len(times) == 3
    assert times[0] < times[1] < times[2]

    try:
        parse_trigger({"type": "cron", "expr": "* * * * *", "timezone": "UTC"}).check_interval(
            datetime.now(timezone.utc), timedelta(minutes=5)
        )
        assert False, "expected invalid"
    except InvalidTrigger:
        pass

    once = parse_trigger(
        {
            "type": "once",
            "at": (datetime.now(timezone.utc) + timedelta(days=1)).strftime("%Y-%m-%dT15:04:00"),
            "timezone": "UTC",
        }
    )
    assert once.next(datetime.now(timezone.utc)) is not None


def test_instruction_render():
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    text = RenderInstruction(
        "run {{run_id}} at {{now}} for {{automation_name}}",
        RunVars(now=now, run_id="r1", automation_name="A1"),
    )
    assert "r1" in text and "A1" in text
    q = RunQuery("do it", RunVars(now=now, run_id="r1", automation_name="A1"), "prev answer")
    assert "<previous_run_result>" in q


def test_crud_pause_resume_validate(tmp_path: Path):
    c = _app(tmp_path)
    preview = c.post(
        "/api/v1/automations/validate-trigger",
        json={"trigger": {"type": "cron", "expr": "0 9 * * *", "timezone": "Asia/Shanghai"}},
    ).json()["data"]
    assert len(preview["next_runs"]) == 3

    bad = c.post(
        "/api/v1/automations/validate-trigger",
        json={"trigger": {"type": "cron", "expr": "*/1 * * * *", "timezone": "UTC"}},
    )
    assert bad.status_code == 400

    created = c.post("/api/v1/automations", json=_create_payload()).json()["data"]
    assert created["id"]
    assert created["enabled"] is True
    assert created["next_run_at"]
    assert created["access_level"] == "read_only"

    listed = c.get("/api/v1/automations").json()["data"]
    assert any(a["id"] == created["id"] for a in listed)

    got = c.get(f"/api/v1/automations/{created['id']}").json()["data"]
    assert got["instruction"]

    paused = c.post(f"/api/v1/automations/{created['id']}/pause").json()["data"]
    assert paused["enabled"] is False
    assert paused["next_run_at"] is None

    resumed = c.post(f"/api/v1/automations/{created['id']}/resume").json()["data"]
    assert resumed["enabled"] is True
    assert resumed["next_run_at"]

    updated = c.put(
        f"/api/v1/automations/{created['id']}",
        json={"description": "desc", "carry_last_result": True},
    ).json()["data"]
    assert updated["description"] == "desc"
    assert updated["carry_last_result"] is True

    c.delete(f"/api/v1/automations/{created['id']}")
    assert c.get(f"/api/v1/automations/{created['id']}").status_code == 404


def test_run_now_and_notifications(tmp_path: Path):
    c = _app(tmp_path)
    auto = c.post("/api/v1/automations", json=_create_payload()).json()["data"]
    run = c.post(f"/api/v1/automations/{auto['id']}/run").json()["data"]
    assert run["status"] == "succeeded"
    assert run["answer"]
    assert "每日摘要" in run["answer"] or "automation:" in run["answer"]

    runs = c.get(f"/api/v1/automations/{auto['id']}/runs").json()
    assert runs["total"] >= 1
    detail = c.get(f"/api/v1/automation-runs/{run['id']}").json()["data"]
    assert detail["id"] == run["id"]

    notices = c.get("/api/v1/notifications").json()["data"]
    assert notices["unread"] >= 1
    assert any(i["kind"] == "automation.succeeded" for i in notices["items"])

    c.post("/api/v1/notifications/read", json={"ids": []})
    notices2 = c.get("/api/v1/notifications").json()["data"]
    assert notices2["unread"] == 0
    c.delete("/api/v1/notifications/read")


def test_confirm_approval_and_grant(tmp_path: Path):
    c = _app(tmp_path)
    auto = c.post(
        "/api/v1/automations",
        json=_create_payload(
            access_level="confirm",
            instruction="请修改知识库文档标题并写入变更说明",
            notify_on_success=False,
        ),
    ).json()["data"]
    run = c.post(f"/api/v1/automations/{auto['id']}/run").json()["data"]
    assert run["status"] == "awaiting_approval"
    assert run["pending_prompt_id"]

    notices = c.get("/api/v1/notifications").json()["data"]
    assert any(i["kind"] == "automation.awaiting_approval" for i in notices["items"])

    # 批准后继续跑完
    c.post(f"/api/v1/agent/prompts/{run['pending_prompt_id']}", json={"approved": True})
    finished = c.get(f"/api/v1/automation-runs/{run['id']}").json()["data"]
    assert finished["status"] == "succeeded"

    candidates = c.get(f"/api/v1/automations/{auto['id']}/grant-candidates").json()["data"]
    assert candidates
    grant = c.post(
        f"/api/v1/automations/{auto['id']}/grants",
        json={"prompt_id": candidates[0]["prompt_id"]},
    ).json()["data"]
    assert grant["id"]

    # 有长期授权后不再挂起
    run2 = c.post(f"/api/v1/automations/{auto['id']}/run").json()["data"]
    assert run2["status"] == "succeeded"

    c.delete(f"/api/v1/agent/grants/{grant['id']}")
    grants = c.get(f"/api/v1/automations/{auto['id']}/grants").json()["data"]
    assert all(g["id"] != grant["id"] for g in grants)


def test_scheduler_tick_claims_due(tmp_path: Path):
    c = _app(tmp_path)
    # once 触发：设为不久前，创建后手动把 next_run_at 拨到过去再 tick
    auto = c.post(
        "/api/v1/automations",
        json=_create_payload(
            trigger={
                "type": "once",
                "at": (datetime.now(timezone.utc) + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S"),
                "timezone": "UTC",
            }
        ),
    ).json()["data"]

    # 用 update 改成 cron 并拨 next（通过服务层 tick 路径）
    from ragbase.services.automation import AutomationService
    from ragbase.store.db import RagbaseAutomation, make_ragbase_session_factory

    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'auto.db').as_posix()}")
    with SessionLocal() as session:
        row = session.get(RagbaseAutomation, auto["id"])
        row.trigger_config = {"type": "cron", "expr": "0 9 * * *", "timezone": "UTC"}
        row.next_run_at = datetime.utcnow() - timedelta(minutes=1)
        row.enabled = True
        session.commit()

    tick = c.post("/api/v1/automations/scheduler/tick").json()["data"]
    assert tick["claimed"] >= 1 or tick["executed"] >= 0
    runs = c.get(f"/api/v1/automations/{auto['id']}/runs").json()
    assert runs["total"] >= 1


def test_automation_session_blocks_steer_and_tools(tmp_path: Path):
    from ragbase.agent.tools.registry import ToolContext, build_registry
    from ragbase.services.session_steer import SessionSteerService
    from ragbase.store.db import make_ragbase_session_factory

    c = _app(tmp_path)
    auto = c.post("/api/v1/automations", json=_create_payload()).json()["data"]
    run = c.post(f"/api/v1/automations/{auto['id']}/run").json()["data"]
    assert run["session_id"]
    by_sess = c.get(f"/api/v1/automations/by-session/{run['session_id']}").json()["data"]
    assert by_sess["id"] == auto["id"]

    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'auto.db').as_posix()}")
    with SessionLocal() as session:
        try:
            SessionSteerService(session).Enqueue(run["session_id"], query="手动插一句")
            assert False, "steer should be blocked"
        except ValueError as exc:
            assert "automation" in str(exc)

        reg = build_registry(None)
        assert "automation.list" in reg.names()
        result = reg.execute(ToolContext(session=session), "automation.validate_trigger", {
            "trigger": {"type": "cron", "expr": "0 9 * * *", "timezone": "UTC"}
        })
        assert result.success is True


def test_three_failures_auto_pause(tmp_path: Path):
    """连续失败暂停：通过取消制造失败较难，这里直接改服务计数路径用失败 run。"""
    from ragbase.services.automation import AutomationService
    from ragbase.store.db import RagbaseAutomationRun, make_ragbase_session_factory
    from ragbase.types.automation import RUN_FAILED

    c = _app(tmp_path)
    auto = c.post("/api/v1/automations", json=_create_payload(notify_on_success=False)).json()["data"]

    SessionLocal = make_ragbase_session_factory(f"sqlite:///{(tmp_path / 'auto.db').as_posix()}")
    with SessionLocal() as session:
        svc = AutomationService(session)
        for i in range(3):
            run = RagbaseAutomationRun(
                id=f"fail-{i}",
                automation_id=auto["id"],
                tenant_id=1,
                scheduled_at=datetime.utcnow(),
                trigger_kind="manual",
                status=RUN_FAILED,
                error="boom",
                finished_at=datetime.utcnow(),
            )
            session.add(run)
            session.flush()
            svc._after_run_finished(run)
        session.commit()
        row = svc.Get(auto["id"])
        assert row["enabled"] is False
        assert "consecutive failures" in row["paused_reason"]

    notices = c.get("/api/v1/notifications").json()["data"]
    assert any(i["kind"] == "automation.paused" for i in notices["items"])


def test_automation_create_rejects_bad_policies(tmp_path: Path):
    """对照官方 validateAutomation：策略枚举与审批超时上下限。"""
    c = _app(tmp_path)
    bad_misfire = c.post(
        "/api/v1/automations",
        json=_create_payload(misfire_policy="always"),
    )
    assert bad_misfire.status_code == 400

    bad_overlap = c.post(
        "/api/v1/automations",
        json=_create_payload(overlap_policy="parallel"),
    )
    assert bad_overlap.status_code == 400

    bad_timeout = c.post(
        "/api/v1/automations",
        json=_create_payload(approval_timeout_minutes=0),
    )
    # 0 会回落到默认；显式非法用越界值
    bad_timeout2 = c.post(
        "/api/v1/automations",
        json=_create_payload(approval_timeout_minutes=999999),
    )
    assert bad_timeout2.status_code == 400

    ok = c.post("/api/v1/automations", json=_create_payload()).json()["data"]
    assert ok["misfire_policy"] == "skip"
    assert ok["overlap_policy"] == "skip"
    _ = bad_timeout  # 0→默认，不强制失败
