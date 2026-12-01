"""FastAPI/Starlette 中间件：对白名单路径开 Langfuse 根 Trace。"""

from __future__ import annotations

import json
import re
from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from weknora.tracing.langfuse.context import with_trace
from weknora.tracing.langfuse.manager import GetManager
from weknora.tracing.langfuse.tracer import TraceOptions

_TRACE_PATHS = (
    re.compile(r"^/api/v1/knowledge-chat"),
    re.compile(r"^/api/v1/agent-chat"),
    re.compile(r"^/api/v1/knowledge-search"),
    re.compile(r"^/api/v1/knowledge-bases/.+/hybrid-search"),
    re.compile(r"^/api/v1/knowledge-bases/.+/knowledge/(file|url|manual)"),
    re.compile(r"^/api/v1/knowledge/.+/reparse"),
    re.compile(r"^/api/v1/evaluation"),
    re.compile(r"^/api/v1/wiki"),
)

_SKIP = re.compile(r"^(/health|/api/health|/assets/)")


def should_trace(method: str, path: str) -> bool:
    if _SKIP.search(path or ""):
        return False
    if method.upper() not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
        return False
    return any(p.search(path or "") for p in _TRACE_PATHS)


def _parse_metadata_header(raw: str | None) -> dict:
    if not raw or len(raw) > 4096:
        return {}
    try:
        obj = json.loads(raw)
    except Exception:
        return {}
    if not isinstance(obj, dict):
        return {}
    out = {}
    for k in sorted(obj.keys()):
        if len(out) >= 32:
            break
        v = obj[k]
        if isinstance(v, (str, int, float, bool)) or v is None:
            out[str(k)] = v
    return out


class FastAPIMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        mgr = GetManager()
        path = request.url.path
        method = request.method
        if not mgr or not mgr.Enabled() or not should_trace(method, path):
            return await call_next(request)

        builtin_meta = {
            "http.method": method,
            "http.path": path,
            "http.query": str(request.url.query or ""),
            "request_id": request.headers.get("x-request-id") or "",
        }
        custom = _parse_metadata_header(request.headers.get("x-langfuse-metadata"))
        for k, v in custom.items():
            if k not in builtin_meta:
                builtin_meta[k] = v

        trace = mgr.StartTrace(
            TraceOptions(name=f"{method} {path}", metadata=builtin_meta)
        )
        with_trace(trace)
        try:
            response = await call_next(request)
            trace.Finish(
                output={"status": response.status_code},
                metadata={"response.size": response.headers.get("content-length") or ""},
            )
            return response
        except Exception as exc:
            trace.Finish(output={"error": str(exc)[:300]})
            raise
