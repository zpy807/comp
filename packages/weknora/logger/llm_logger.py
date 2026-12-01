"""LLM_DEBUG_LOG：按请求落盘完整模型调用记录。"""

from __future__ import annotations

import os
import re
import threading
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

_request_id_var: ContextVar[str] = ContextVar("weknora_llm_request_id", default="")

_llm_debug = {
    "enabled": False,
    "dir": "",
}
_lock = threading.Lock()
_SAFE_ID_RE = re.compile(r"[^a-zA-Z0-9_-]")
_MAX_DEBUG_FILENAME_ID = 128


def set_request_id(request_id: str) -> None:
    _request_id_var.set(request_id or "")


def get_request_id() -> str:
    return _request_id_var.get() or ""


@dataclass
class RecordSection:
    title: str
    content: str


@dataclass
class LLMCallRecord:
    call_type: str = "Chat"
    model: str = ""
    duration: float = 0.0  # seconds
    sections: list[RecordSection] = field(default_factory=list)
    error: str = ""


def configure_llm_debug_log() -> None:
    val = (os.getenv("LLM_DEBUG_LOG") or "").strip()
    if not val or val in ("false", "0"):
        return
    if val in ("true", "1"):
        log_path = (os.getenv("LOG_PATH") or "").strip()
        directory = str(Path(log_path).parent / "llm_debug") if log_path else "llm_debug"
    else:
        directory = val
    try:
        Path(directory).mkdir(parents=True, mode=0o700, exist_ok=True)
    except OSError as exc:
        print(f"llm_debug: failed to create dir {directory}: {exc}", file=__import__("sys").stderr)
        return
    _llm_debug["dir"] = directory
    _llm_debug["enabled"] = True
    _cleanup_old(directory, timedelta(days=7))
    print(f"llm_debug: LLM debug log enabled → {directory}/", file=__import__("sys").stderr)


def _cleanup_old(directory: str, max_age: timedelta) -> None:
    cutoff = datetime.now() - max_age
    try:
        for p in Path(directory).iterdir():
            if p.is_file():
                try:
                    if datetime.fromtimestamp(p.stat().st_mtime) < cutoff:
                        p.unlink(missing_ok=True)
                except OSError:
                    pass
    except OSError:
        pass


def LLMDebugEnabled() -> bool:
    return bool(_llm_debug["enabled"])


def _build_filename(req_id: str) -> str:
    safe = _SAFE_ID_RE.sub("_", req_id or "")
    if len(safe) > _MAX_DEBUG_FILENAME_ID:
        safe = safe[:_MAX_DEBUG_FILENAME_ID]
    if safe.strip("_"):
        return f"{safe}.log"
    return datetime.now().strftime("%Y%m%d_%H%M%S.%f")[:-3] + ".log"


def _format_record(r: LLMCallRecord) -> str:
    sep = f"================ {r.call_type} ================"
    lines = ["", sep, f"Time:     {datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]}", f"Model:    {r.model}"]
    if r.duration > 0:
        lines.append(f"Duration: {r.duration * 1000:.0f}ms")
    for s in r.sections:
        lines.append(f"\n---------- {s.title} ----------")
        lines.append(s.content if s.content.endswith("\n") else s.content + "\n")
    if r.error:
        lines.append("\n---------- Error ----------")
        lines.append(r.error)
    lines.append("=" * len(sep))
    lines.append("")
    return "\n".join(lines)


def LLMDebugLog(ctx: Any, record: LLMCallRecord | None) -> None:
    if not _llm_debug["enabled"] or record is None:
        return
    text = _format_record(record)
    req_id = get_request_id()
    if not req_id and ctx is not None:
        req_id = str(getattr(ctx, "request_id", "") or "")
    filename = _build_filename(req_id)
    path = Path(_llm_debug["dir"]) / filename
    with _lock:
        try:
            with path.open("a", encoding="utf-8") as f:
                f.write(text)
        except OSError as exc:
            print(f"llm_debug: open {path}: {exc}", file=__import__("sys").stderr)


# 模块导入时读取环境变量（与 Go init 对齐）
configure_llm_debug_log()
