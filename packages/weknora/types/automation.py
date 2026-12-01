"""自动化类型与常量（对齐 Go internal/types/automation.go）。"""

from __future__ import annotations

from typing import Any

TRIGGER_CRON = "cron"
TRIGGER_ONCE = "once"

SESSION_PER_RUN = "per_run"
SESSION_PERSISTENT = "persistent"

POLICY_SKIP = "skip"
POLICY_RUN_ONCE = "run_once"
POLICY_QUEUE = "queue"

RUN_SCHEDULE = "schedule"
RUN_MANUAL = "manual"
RUN_MISFIRE = "misfire"

RUN_QUEUED = "queued"
RUN_RUNNING = "running"
RUN_AWAITING_APPROVAL = "awaiting_approval"
RUN_SUCCEEDED = "succeeded"
RUN_FAILED = "failed"
RUN_CANCELLED = "cancelled"
RUN_SKIPPED = "skipped"
RUN_NEEDS_ATTENTION = "needs_attention"

ACCESS_READ_ONLY = "read_only"
ACCESS_CONFIRM = "confirm"
ACCESS_AUTO_WRITE = "auto_write"

NOTIF_SUCCEEDED = "automation.succeeded"
NOTIF_FAILED = "automation.failed"
NOTIF_AWAITING = "automation.awaiting_approval"
NOTIF_PAUSED = "automation.paused"

SESSION_KIND_AUTOMATION = "automation"

MAX_PER_TENANT = 100
RETENTION = 200
MIN_INTERVAL_SEC = 300
DEFAULT_MAX_DURATION_MIN = 30
MAX_DURATION_MIN = 240
DEFAULT_APPROVAL_TIMEOUT_MIN = 1440
MIN_APPROVAL_TIMEOUT_MIN = 5
MAX_APPROVAL_TIMEOUT_MIN = 7 * 24 * 60
FAILURES_BEFORE_PAUSE = 3
MAX_INSTRUCTION_LEN = 20000
MAX_NAME_LEN = 100
MAX_CONCURRENT = 4

ACTIVE_RUN_STATUSES = (RUN_QUEUED, RUN_RUNNING, RUN_AWAITING_APPROVAL)
FINISHED_RUN_STATUSES = (
    RUN_SUCCEEDED,
    RUN_FAILED,
    RUN_CANCELLED,
    RUN_SKIPPED,
    RUN_NEEDS_ATTENTION,
)


def is_run_active(status: str) -> bool:
    return status in (RUN_RUNNING, RUN_AWAITING_APPROVAL)


def is_run_finished(status: str) -> bool:
    return status in FINISHED_RUN_STATUSES


def default_limits() -> dict[str, Any]:
    return {"max_duration_minutes": 0}


def normalize_trigger(raw: dict[str, Any] | None) -> dict[str, Any]:
    t = dict(raw or {})
    return {
        "type": str(t.get("type") or "").strip(),
        "expr": str(t.get("expr") or "").strip(),
        "at": str(t.get("at") or "").strip(),
        "timezone": str(t.get("timezone") or "").strip(),
    }
