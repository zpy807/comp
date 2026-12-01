"""公开认证端点 IP 限流（对齐 Go middleware/auth_public_ratelimit.go）。"""

from __future__ import annotations

from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from weknora.ratelimit.limiter import new_public_auth_limiter

_LIMITER = new_public_auth_limiter()
_PUBLIC_AUTH_PATHS = (
    "/api/v1/auth/invitations/lookup",
    "/api/v1/auth/register-by-invite",
)
PUBLIC_AUTH_RATE_LIMIT_MAX = 30


def public_auth_allow(ip: str) -> bool:
    return _LIMITER.Allow(ip or "_unknown_", PUBLIC_AUTH_RATE_LIMIT_MAX)


def reset_public_auth_limiter_for_tests() -> None:
    global _LIMITER
    _LIMITER = new_public_auth_limiter()


class PublicAuthRateLimitMiddleware(BaseHTTPMiddleware):
    """对邀请 lookup / 邀请注册接口按 IP 限流，超限 429。"""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        path = request.url.path or ""
        if path in _PUBLIC_AUTH_PATHS:
            ip = request.client.host if request.client else "_unknown_"
            if not public_auth_allow(ip):
                return JSONResponse(
                    status_code=429,
                    content={
                        "success": False,
                        "error": "too many requests; please retry shortly",
                        "code": "too_many_requests",
                    },
                )
        return await call_next(request)
