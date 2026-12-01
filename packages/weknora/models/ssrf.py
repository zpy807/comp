"""模型 base_url 校验：仅 http/https，禁止 file 等；内网私网地址放行。

文档解析用的严格 SSRF 会拦私网；模型页面向内网 OpenAI 兼容服务，策略更松。
"""

from __future__ import annotations

from urllib.parse import urlparse


def validate_model_base_url(raw_url: str) -> tuple[bool, str]:
    """返回 (ok, reason)。空 URL 视为未填，由调用方决定是否必填。"""
    url = (raw_url or "").strip()
    if not url:
        return True, ""
    try:
        parsed = urlparse(url)
    except Exception:
        return False, "invalid url"
    scheme = (parsed.scheme or "").lower()
    if scheme in ("file", "ftp", "data", "javascript", "dict", "gopher"):
        return False, f"scheme {scheme} not allowed"
    if scheme not in ("http", "https"):
        return False, "only http/https allowed"
    if not parsed.hostname:
        return False, "missing host"
    return True, ""
