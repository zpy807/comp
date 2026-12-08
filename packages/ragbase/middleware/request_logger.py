"""RequestID + 访问日志中间件（对齐 Go middleware/logger.go）。"""

from __future__ import annotations

import re
import time
import uuid
from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from ragbase.logger import llm_logger
from ragbase.logger import logger as wlog

_SENSITIVE_QUERY = re.compile(r"(token|code|state|password|secret|api_key)=([^&]*)", re.I)
_SKIP_BODY = re.compile(r"^(/assets/|/health|/api/health)")


def _sanitize_query(q: str) -> str:
    return _SENSITIVE_QUERY.sub(r"\1=***", q or "")


def new_request_id() -> str:
    return uuid.uuid4().hex


class RequestIDMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        rid = request.headers.get("x-request-id") or new_request_id()
        llm_logger.set_request_id(rid)
        request.state.request_id = rid
        start = time.time()
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        path = request.url.path
        if not _SKIP_BODY.search(path or ""):
            latency_ms = int((time.time() - start) * 1000)
            wlog.info(
                None,
                "http",
                method=request.method,
                path=path,
                query=_sanitize_query(str(request.url.query or "")),
                status=response.status_code,
                latency_ms=latency_ms,
                request_id=rid,
                client_ip=request.client.host if request.client else "",
            )
        return response
