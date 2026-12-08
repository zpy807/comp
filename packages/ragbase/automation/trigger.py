"""触发器解析（对齐 Go internal/automation/trigger.go）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter

from ragbase.types.automation import TRIGGER_CRON, TRIGGER_ONCE, normalize_trigger

DefaultMinInterval = timedelta(minutes=5)


class InvalidTrigger(ValueError):
    def __init__(self, message: str):
        super().__init__(f"invalid trigger: {message}")


_ONCE_LAYOUTS = (
    "%Y-%m-%dT%H:%M:%S.%f%z",
    "%Y-%m-%dT%H:%M:%S%z",
    "%Y-%m-%dT%H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d %H:%M",
)

_DESCRIPTORS = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}


def _parse_once(at: str, loc: ZoneInfo | timezone) -> datetime:
    raw = at.strip()
    # RFC3339 with Z
    if raw.endswith("Z"):
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(timezone.utc)
        except ValueError:
            pass
    try:
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=loc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        pass
    for layout in _ONCE_LAYOUTS:
        try:
            dt = datetime.strptime(raw, layout)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=loc)
            return dt.astimezone(timezone.utc)
        except ValueError:
            continue
    raise InvalidTrigger(f'cannot read {at!r} as a time; use RFC3339 or "2006-01-02 15:04"')


def _normalize_cron_expr(expr: str) -> str:
    expr = expr.strip()
    if expr.startswith("@"):
        mapped = _DESCRIPTORS.get(expr.lower())
        if not mapped:
            raise InvalidTrigger(f"unknown descriptor {expr!r}")
        return mapped
    fields = expr.split()
    if len(fields) == 6:
        # 六字段：丢掉秒，保留分起（与上游分钟粒度一致地做间隔检查）
        return " ".join(fields[1:])
    if len(fields) == 5:
        return expr
    raise InvalidTrigger(f"cron expression must have 5 or 6 fields: {expr!r}")


class Schedule:
    def __init__(self, trigger: dict[str, Any], location: ZoneInfo | timezone, *, cron_expr: str = "", once: datetime | None = None):
        self.trigger = trigger
        self.location = location
        self._cron_expr = cron_expr
        self._once = once

    def next(self, after: datetime) -> datetime | None:
        after = after.astimezone(timezone.utc) if after.tzinfo else after.replace(tzinfo=timezone.utc)
        if self._once is not None:
            return self._once if self._once > after else None
        # croniter 在指定时区墙上时间推进
        base = after.astimezone(self.location)
        it = croniter(self._cron_expr, base)
        nxt = it.get_next(datetime)
        if nxt.tzinfo is None:
            nxt = nxt.replace(tzinfo=self.location)
        return nxt.astimezone(timezone.utc)

    def upcoming(self, after: datetime, n: int) -> list[datetime]:
        out: list[datetime] = []
        cur = after
        for _ in range(max(0, n)):
            nxt = self.next(cur)
            if nxt is None:
                break
            out.append(nxt)
            cur = nxt
        return out

    def check_interval(self, from_time: datetime, min_interval: timedelta) -> None:
        if not self._cron_expr or min_interval.total_seconds() <= 0:
            return
        times = self.upcoming(from_time, 64)
        for i in range(1, len(times)):
            gap = times[i] - times[i - 1]
            if gap < min_interval:
                raise InvalidTrigger(f"runs would be {gap} apart; the minimum is {min_interval}")


def parse_trigger(raw: dict[str, Any] | None) -> Schedule:
    t = normalize_trigger(raw)
    tz_name = t["timezone"]
    loc: ZoneInfo | timezone = timezone.utc
    if tz_name:
        try:
            loc = ZoneInfo(tz_name)
        except ZoneInfoNotFoundError as exc:
            raise InvalidTrigger(f"unknown timezone {tz_name!r}") from exc

    typ = t["type"]
    if typ == TRIGGER_CRON:
        if not t["expr"]:
            raise InvalidTrigger("a cron trigger needs an expression")
        if t["expr"].startswith("CRON_TZ=") or t["expr"].startswith("TZ="):
            raise InvalidTrigger("set the timezone field instead of a TZ prefix")
        if not croniter.is_valid(_normalize_cron_expr(t["expr"]) if not t["expr"].startswith("@") else _DESCRIPTORS.get(t["expr"].lower(), t["expr"])):
            # 描述符先映射再校验
            pass
        try:
            expr = _normalize_cron_expr(t["expr"])
        except InvalidTrigger:
            raise
        if not croniter.is_valid(expr):
            raise InvalidTrigger(f"invalid cron expression: {t['expr']}")
        return Schedule(t, loc, cron_expr=expr)

    if typ == TRIGGER_ONCE:
        if not t["at"]:
            raise InvalidTrigger("a once trigger needs a time")
        if t["expr"]:
            raise InvalidTrigger("a once trigger takes no expression")
        at = _parse_once(t["at"], loc)
        t["at"] = at.isoformat().replace("+00:00", "Z")
        return Schedule(t, loc, once=at)

    raise InvalidTrigger(f"unknown trigger type {typ!r}")
