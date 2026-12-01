"""联网搜索与抓取：默认 DuckDuckGo HTML，或 HTTP JSON 提供方。"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from weknora.agent.errors import ConfigError
from weknora.agent.types import ToolResult

_USER_AGENT = "WeKnora-Agent/1.0 (+https://weknora.local)"
_TITLE_RE = re.compile(r"<a[^>]+class=\"result__a\"[^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>", re.I | re.S)
_SNIPPET_RE = re.compile(r"class=\"result__snippet\"[^>]*>(.*?)</(?:a|div)>", re.I | re.S)
_TAG_RE = re.compile(r"<[^>]+>")


def _env_disabled() -> bool:
    return (os.environ.get("WEB_SEARCH_DISABLED") or "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def _provider_url() -> str:
    return (os.environ.get("WEB_SEARCH_PROVIDER_URL") or "").strip()


def _block_private() -> bool:
    return (os.environ.get("WEB_FETCH_BLOCK_PRIVATE") or "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )


def _strip_html(text: str) -> str:
    return _TAG_RE.sub("", text or "").replace("&amp;", "&").replace("&quot;", '"').strip()


def _host_is_private(host: str) -> bool:
    host = (host or "").strip().lower()
    if not host or host in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return True
    for info in infos:
        ip = info[4][0]
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if (
            addr.is_private
            or addr.is_loopback
            or addr.is_link_local
            or addr.is_reserved
            or addr.is_multicast
        ):
            return True
    return False


def assert_safe_url(url: str) -> urllib.parse.ParseResult:
    """仅允许 http(s)；可选拦截内网 IP。"""
    raw = (url or "").strip()
    if not raw:
        raise ValueError("url required")
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("only http/https urls are allowed")
    if not parsed.netloc:
        raise ValueError("invalid url")
    if _block_private() and _host_is_private(parsed.hostname or ""):
        raise ValueError("private/loopback addresses are blocked")
    return parsed


def _http_get(url: str, *, timeout: float = 15.0) -> tuple[int, str, str]:
    assert_safe_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        charset = resp.headers.get_content_charset() or "utf-8"
        raw = resp.read()
        try:
            text = raw.decode(charset, errors="replace")
        except LookupError:
            text = raw.decode("utf-8", errors="replace")
        return int(resp.status), str(resp.geturl()), text


def _http_json(url: str, *, timeout: float = 15.0) -> Any:
    _status, _final, text = _http_get(url, timeout=timeout)
    return json.loads(text)


def duckduckgo_search(query: str, *, max_results: int = 5) -> list[dict[str, Any]]:
    q = urllib.parse.quote_plus(query)
    url = f"https://html.duckduckgo.com/html/?q={q}"
    _status, _final, html = _http_get(url, timeout=20.0)
    titles = list(_TITLE_RE.finditer(html))
    snippets = list(_SNIPPET_RE.finditer(html))
    out: list[dict[str, Any]] = []
    for i, m in enumerate(titles[: max(1, max_results)]):
        href = urllib.parse.unquote(m.group(1))
        # DDG 常包一层 redirect
        if "uddg=" in href:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
            href = (qs.get("uddg") or [href])[0]
        snip = _strip_html(snippets[i].group(1)) if i < len(snippets) else ""
        out.append(
            {
                "title": _strip_html(m.group(2)),
                "url": href,
                "snippet": snip,
            }
        )
    return out


def provider_search(query: str, *, max_results: int = 5) -> list[dict[str, Any]]:
    base = _provider_url()
    if not base:
        raise ConfigError("WEB_SEARCH_PROVIDER_URL is empty")
    sep = "&" if "?" in base else "?"
    url = f"{base}{sep}q={urllib.parse.quote_plus(query)}&count={int(max_results)}"
    data = _http_json(url)
    if isinstance(data, dict):
        rows = data.get("results") or data.get("data") or data.get("items") or []
    elif isinstance(data, list):
        rows = data
    else:
        rows = []
    out = []
    for row in rows[: max(1, max_results)]:
        if not isinstance(row, dict):
            continue
        out.append(
            {
                "title": str(row.get("title") or row.get("name") or ""),
                "url": str(row.get("url") or row.get("link") or ""),
                "snippet": str(row.get("snippet") or row.get("description") or ""),
            }
        )
    return out


def web_search(ctx, args: dict[str, Any]) -> ToolResult:
    if _env_disabled() and not _provider_url():
        raise ConfigError("web_search is explicitly disabled and no provider is configured")
    query = str(args.get("query") or args.get("q") or "").strip()
    if not query:
        return ToolResult(success=False, error="query required", output="query required")
    max_results = int(args.get("count") or args.get("max_results") or 5)
    max_results = max(1, min(max_results, 20))
    try:
        if _provider_url():
            results = provider_search(query, max_results=max_results)
        else:
            results = duckduckgo_search(query, max_results=max_results)
    except ConfigError:
        raise
    except Exception as exc:  # noqa: BLE001
        return ToolResult(success=False, error=str(exc), output=f"web_search failed: {exc}")
    lines = [f"{i}. {r.get('title')} — {r.get('url')}\n   {r.get('snippet')}" for i, r in enumerate(results, 1)]
    return ToolResult(
        success=True,
        output="\n".join(lines) if lines else "未找到结果",
        data={"results": results, "query": query},
    )


def web_fetch(ctx, args: dict[str, Any]) -> ToolResult:
    if _env_disabled() and not _provider_url():
        # fetch 仍允许直接 URL；仅当显式禁用且无提供方时拦搜索态抓取可放宽
        pass
    url = str(args.get("url") or args.get("link") or "").strip()
    if not url:
        return ToolResult(success=False, error="url required", output="url required")
    max_chars = int(args.get("max_chars") or 8000)
    try:
        status, final_url, text = _http_get(url, timeout=20.0)
    except Exception as exc:  # noqa: BLE001
        return ToolResult(success=False, error=str(exc), output=f"web_fetch failed: {exc}")
    # 粗提取正文
    body = text
    m = re.search(r"<body[^>]*>(.*)</body>", text, re.I | re.S)
    if m:
        body = m.group(1)
    body = _strip_html(body)
    body = re.sub(r"\s+\n", "\n", body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    excerpt = body[: max(500, max_chars)]
    return ToolResult(
        success=True,
        output=excerpt or "(空页面)",
        data={"url": final_url, "status": status, "content": excerpt},
    )


__all__ = ["web_search", "web_fetch", "assert_safe_url", "duckduckgo_search"]
