"""Ollama HTTP 客户端：标签探测与流式拉取。"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from ragbase.config.loader import get_app_config

# 初始化队列任务（进程内，对齐 Go downloadTasks）
_TASKS: dict[str, "DownloadTask"] = {}
_TASKS_LOCK = threading.Lock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ollama_base_url() -> str:
    return get_app_config().ollama_base_url.rstrip("/")


def _http_get_json(url: str, *, timeout: float = 5.0) -> dict[str, Any]:
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def probe_status() -> dict[str, Any]:
    """探测 Ollama 是否可用；不可达时 available=false，不抛错。"""
    base = ollama_base_url()
    try:
        data = _http_get_json(f"{base}/api/tags", timeout=3.0)
        version = ""
        # /api/version 可选
        try:
            ver = _http_get_json(f"{base}/api/version", timeout=2.0)
            version = str(ver.get("version") or "")
        except Exception:
            version = ""
        _ = data
        out: dict[str, Any] = {"available": True, "baseUrl": base}
        if version:
            out["version"] = version
        return out
    except Exception as e:
        return {"available": False, "error": str(e)[:300], "baseUrl": base}


def list_installed_models() -> list[dict[str, Any]]:
    """列出本机已装模型（对齐 OllamaModelInfo）。"""
    base = ollama_base_url()
    data = _http_get_json(f"{base}/api/tags", timeout=10.0)
    rows = []
    for m in data.get("models") or []:
        if not isinstance(m, dict):
            continue
        rows.append(
            {
                "name": str(m.get("name") or ""),
                "size": int(m.get("size") or 0),
                "digest": str(m.get("digest") or ""),
                "modified_at": str(m.get("modified_at") or m.get("modifiedAt") or ""),
            }
        )
    return rows


def check_models_installed(names: list[str]) -> dict[str, bool]:
    installed = {str(m.get("name") or "") for m in list_installed_models()}
    # Ollama 标签可能带 :latest
    installed_base = {n.split(":")[0] for n in installed}
    out: dict[str, bool] = {}
    for name in names:
        n = str(name or "").strip()
        if not n:
            continue
        out[n] = n in installed or n.split(":")[0] in installed_base or any(
            x == n or x.startswith(n + ":") for x in installed
        )
    return out


ProgressCallback = Callable[[float, str], None]


def pull_model(model_name: str, *, on_progress: ProgressCallback | None = None) -> None:
    """流式 POST /api/pull；进度 completed/total → 0-100。失败抛异常。"""
    name = (model_name or "").strip()
    if not name:
        raise ValueError("modelName required")
    base = ollama_base_url()
    body = json.dumps({"name": name, "stream": True}).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/api/pull",
        data=body,
        headers={"Content-Type": "application/json", "Accept": "application/x-ndjson"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=43200) as resp:
            while True:
                line = resp.readline()
                if not line:
                    break
                text = line.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                try:
                    evt = json.loads(text)
                except json.JSONDecodeError:
                    continue
                if evt.get("error"):
                    raise RuntimeError(str(evt["error"]))
                status = str(evt.get("status") or "")
                completed = float(evt.get("completed") or 0)
                total = float(evt.get("total") or 0)
                progress = 0.0
                if total > 0 and completed >= 0:
                    progress = min(100.0, completed / total * 100.0)
                if status.lower() in ("success", "complete", "completed"):
                    progress = 100.0
                if on_progress:
                    on_progress(progress, status)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"ollama pull HTTP {e.code}: {detail[:500]}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"ollama unreachable: {e}") from e


@dataclass
class DownloadTask:
    id: str
    modelName: str
    status: str = "pending"  # pending|downloading|completed|failed
    progress: float = 0.0
    message: str = ""
    startTime: str = field(default_factory=_now_iso)
    endTime: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id,
            "modelName": self.modelName,
            "status": self.status,
            "progress": self.progress,
            "message": self.message,
            "startTime": self.startTime,
        }
        if self.endTime:
            out["endTime"] = self.endTime
        return out


def reset_download_tasks_for_tests() -> None:
    with _TASKS_LOCK:
        _TASKS.clear()


def get_download_task(task_id: str) -> DownloadTask | None:
    with _TASKS_LOCK:
        return _TASKS.get(task_id)


def list_download_tasks() -> list[dict[str, Any]]:
    with _TASKS_LOCK:
        return [t.to_dict() for t in _TASKS.values()]


def start_download(model_name: str) -> dict[str, Any]:
    """启动异步拉取；已安装则直接 completed。"""
    name = (model_name or "").strip()
    if not name:
        raise ValueError("modelName required")

    # 已在装
    try:
        installed = check_models_installed([name])
        if installed.get(name):
            return {
                "modelName": name,
                "status": "completed",
                "progress": 100.0,
            }
    except Exception:
        pass

    with _TASKS_LOCK:
        for t in _TASKS.values():
            if t.modelName == name and t.status in ("pending", "downloading"):
                return {
                    "taskId": t.id,
                    "modelName": t.modelName,
                    "status": t.status,
                    "progress": t.progress,
                }
        task = DownloadTask(id=uuid.uuid4().hex, modelName=name, status="pending")
        _TASKS[task.id] = task

    def _run() -> None:
        with _TASKS_LOCK:
            task.status = "downloading"
            task.message = "pulling"

        def on_progress(progress: float, message: str) -> None:
            with _TASKS_LOCK:
                task.progress = progress
                task.message = message or task.message
                if progress >= 100:
                    task.status = "downloading"

        try:
            pull_model(name, on_progress=on_progress)
            with _TASKS_LOCK:
                task.status = "completed"
                task.progress = 100.0
                task.message = "success"
                task.endTime = _now_iso()
        except Exception as e:
            with _TASKS_LOCK:
                task.status = "failed"
                task.message = str(e)[:500]
                task.endTime = _now_iso()

    threading.Thread(target=_run, daemon=True).start()
    return {
        "taskId": task.id,
        "modelName": task.modelName,
        "status": task.status,
        "progress": task.progress,
    }
