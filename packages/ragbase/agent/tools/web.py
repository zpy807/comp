"""联网搜索与抓取：默认 DuckDuckGo HTML，或 HTTP JSON 提供方。"""

from __future__ import annotations

import ipaddress
import json
import os
import queue
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from ragbase.agent.errors import ConfigError
from ragbase.agent.types import ToolResult

_USER_AGENT = "Ragbase-Agent/1.0 (+https://ragbase.local)"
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


_PAGE_HANDLES: dict[str, str] = {}  # url://N -> https://...
_PAGE_BY_URL: dict[str, str] = {}  # https://... -> url://N
_PAGE_HANDLE_LOCK = threading.Lock()


def reset_web_page_handles_for_tests() -> None:
    with _PAGE_HANDLE_LOCK:
        _PAGE_HANDLES.clear()
        _PAGE_BY_URL.clear()


def register_web_page(url: str, title: str = "") -> str:
    """对照 RegisterWeb：给真实 URL 分配 url://N 句柄。"""
    raw = (url or "").strip()
    if not raw:
        return ""
    with _PAGE_HANDLE_LOCK:
        if raw in _PAGE_BY_URL:
            return _PAGE_BY_URL[raw]
        handle = f"url://{len(_PAGE_HANDLES) + 1}"
        _PAGE_HANDLES[handle] = raw
        _PAGE_BY_URL[raw] = handle
        return handle


def resolve_web_page_handle(handle: str) -> str | None:
    """把 url://N / 遗留 wN 还原成真实 URL；未知返回 None。"""
    key = (handle or "").strip()
    if not key:
        return None
    with _PAGE_HANDLE_LOCK:
        if key in _PAGE_HANDLES:
            return _PAGE_HANDLES[key]
        lower = key.lower()
        if lower.startswith("w") and lower[1:].isdigit():
            mapped = f"url://{lower[1:]}"
            return _PAGE_HANDLES.get(mapped)
    return None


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
    # 对照官方：给模型看 url://N，真实 URL 放 source_url
    enriched: list[dict[str, Any]] = []
    for r in results:
        row = dict(r)
        real = str(row.get("url") or "").strip()
        handle = register_web_page(real, str(row.get("title") or ""))
        if handle:
            row["source_url"] = real
            row["url"] = handle
            row["page_id"] = handle
        enriched.append(row)
    lines = [
        f"{i}. {r.get('title')} — {r.get('url')}\n   {r.get('snippet')}"
        for i, r in enumerate(enriched, 1)
    ]
    return ToolResult(
        success=True,
        output="\n".join(lines) if lines else "未找到结果",
        data={"results": enriched, "query": query},
    )


WEB_PAGE_CACHE_LIMIT = 8
DEFAULT_STRAGGLER_BUDGET = 15.0


class MemoryWebPageSource:
    """对照官方 memoryWebPages：进程内页面落盘。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.pages: dict[str, str] = {}
        self.fail = False

    def Save(self, content: str) -> str:
        with self._lock:
            if self.fail:
                raise RuntimeError("storage unavailable")
            path = f"web://page-{len(self.pages)}"
            self.pages[path] = content
            return path

    def Read(self, path: str) -> bytes:
        with self._lock:
            if path not in self.pages:
                raise FileNotFoundError(f"unavailable page: {path}")
            return self.pages[path].encode("utf-8")


class _PageSnapshot:
    __slots__ = ("content", "path", "storage_error")

    def __init__(self, content: str = "", path: str = "", storage_error: str = "") -> None:
        self.content = content
        self.path = path
        self.storage_error = storage_error


class WebFetchState:
    """对照 WebFetchTool：缓存 + 落盘 + straggler 预算。"""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.pages: dict[str, _PageSnapshot] = {}
        self.order: list[str] = []
        self.source: MemoryWebPageSource | None = MemoryWebPageSource()
        self.straggler_budget = DEFAULT_STRAGGLER_BUDGET
        self._loader = None  # 测试可注入 (url, cancel_event) -> text

    def reset(self) -> None:
        with self.lock:
            self.pages.clear()
            self.order.clear()
            self.source = MemoryWebPageSource()
            self.straggler_budget = DEFAULT_STRAGGLER_BUDGET
            self._loader = None


_FETCH_STATE = WebFetchState()


def reset_web_fetch_cache_for_tests() -> None:
    _FETCH_STATE.reset()
    reset_web_page_handles_for_tests()


def set_web_fetch_loader_for_tests(loader) -> None:
    """测试注入：loader(url, cancel_event) -> 全文。"""
    _FETCH_STATE._loader = loader


def set_web_fetch_page_source_for_tests(source: MemoryWebPageSource | None) -> None:
    _FETCH_STATE.source = source


def set_web_fetch_straggler_budget_for_tests(seconds: float) -> None:
    _FETCH_STATE.straggler_budget = float(seconds)


def _is_page_handle(value: str) -> bool:
    """对照 IsPageHandleShaped：url://N 或遗留 wN。"""
    lower = (value or "").strip().lower()
    if lower.startswith("url://"):
        digits = lower[6:]
    elif lower.startswith("w") and lower[1:].isdigit():
        digits = lower[1:]
    else:
        return False
    return bool(digits) and digits.isdigit()


def _extract_text(html: str) -> str:
    body = html
    m = re.search(r"<body[^>]*>(.*)</body>", html, re.I | re.S)
    if m:
        body = m.group(1)
    body = _strip_html(body)
    body = re.sub(r"\s+\n", "\n", body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    return body


def _store_page(url: str, *, cancel_event: threading.Event | None = None) -> _PageSnapshot:
    """抓取全文并尽量落盘；对照 storePage。"""
    if cancel_event is not None and cancel_event.is_set():
        raise TimeoutError("timed out waiting for page snapshot")
    loader = _FETCH_STATE._loader
    if loader is not None:
        content = str(loader(url, cancel_event) or "")
    else:
        _status, _final, text = _http_get(url, timeout=20.0)
        if cancel_event is not None and cancel_event.is_set():
            raise TimeoutError("timed out waiting for page snapshot")
        content = _extract_text(text)
    if not content.strip():
        raise ValueError("page contains no readable content")
    page = _PageSnapshot(content=content)
    source = _FETCH_STATE.source
    if source is not None:
        try:
            page.path = source.Save(content)
        except Exception:  # noqa: BLE001
            page.storage_error = (
                "full page could not be saved; continuation is limited to this run's cache"
            )
    return page


def _remember_snapshot(url: str, page: _PageSnapshot) -> None:
    with _FETCH_STATE.lock:
        if len(_FETCH_STATE.order) >= WEB_PAGE_CACHE_LIMIT:
            old = _FETCH_STATE.order.pop(0)
            _FETCH_STATE.pages.pop(old, None)
        _FETCH_STATE.pages[url] = page
        _FETCH_STATE.order.append(url)


def _load_page_snapshot(
    url: str, *, offset: int = 0, cancel_event: threading.Event | None = None
) -> _PageSnapshot:
    with _FETCH_STATE.lock:
        cached = _FETCH_STATE.pages.get(url)
    if cached is not None:
        return cached
    page = _store_page(url, cancel_event=cancel_event)
    _remember_snapshot(url, page)
    return page


def _load_page_text(url: str) -> str:
    """兼容旧调用：只取正文。"""
    return _load_page_snapshot(url).content


def _normalize_items(args: dict[str, Any]) -> list[dict[str, Any]] | str:
    """解析官方 items 批量入参；兼容单 url；双编码 items 字符串可解开。"""
    raw_items = args.get("items")
    if isinstance(raw_items, str) and raw_items.strip():
        try:
            decoded = json.loads(raw_items)
            if isinstance(decoded, list):
                raw_items = decoded
        except Exception:  # noqa: BLE001
            return "failed to parse items"
    if isinstance(raw_items, list) and raw_items:
        items: list[dict[str, Any]] = []
        for row in raw_items:
            if isinstance(row, str):
                items.append({"url": row})
            elif isinstance(row, dict):
                items.append(row)
            else:
                return "failed to parse items"
        return items
    url = str(args.get("url") or args.get("link") or "").strip()
    if not url:
        return []
    item: dict[str, Any] = {"url": url}
    if args.get("offset") is not None:
        item["offset"] = args.get("offset")
    if args.get("limit") is not None:
        item["limit"] = args.get("limit")
    elif args.get("max_chars") is not None:
        item["limit"] = args.get("max_chars")
    return [item]


def _failed_item(url: str, code: str, message: str, *, retryable: bool = False) -> dict[str, Any]:
    data = {
        "url": url,
        "status": "failed",
        "retryable": retryable,
        "error_code": code,
        "error_message": message,
    }
    output = (
        f"URL: {url}\nStatus: failed\nRetryable: {str(retryable).lower()}\n"
        f"Error code: {code}\nError: {message}\n"
    )
    return {"output": output, "data": data, "status": "failed"}


def _skipped_item(url: str) -> dict[str, Any]:
    message = "duplicate URL skipped in this batch"
    return {
        "output": f"URL: {url}\nStatus: skipped\nRetryable: false\nReason: {message}\n",
        "data": {
            "url": url,
            "status": "skipped",
            "retryable": False,
            "error_code": "duplicate_url",
            "error_message": message,
        },
        "status": "skipped",
    }


def _fetch_one_item(
    item: dict[str, Any],
    *,
    page_budget: int,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    display_url = str(item.get("url") or "").strip()
    fetch_url = display_url
    if _is_page_handle(display_url):
        resolved = resolve_web_page_handle(display_url)
        if not resolved:
            return _failed_item(
                display_url,
                "unknown_page_reference",
                "page reference was not supplied; use a returned page reference or an absolute HTTP(S) URL",
            )
        fetch_url = resolved
    try:
        assert_safe_url(fetch_url)
    except Exception as exc:  # noqa: BLE001
        return _failed_item(display_url, "invalid_url", str(exc))
    if len(fetch_url) > 2048:
        return _failed_item(
            display_url[:2048],
            "invalid_url",
            "url must be a known url://N page ID or an absolute HTTP(S) URL",
        )
    try:
        offset = int(item.get("offset") or 0)
        limit = int(item.get("limit") or 0)
    except (TypeError, ValueError):
        return _failed_item(
            display_url,
            "invalid_arguments",
            "offset must be non-negative and limit must be between 1 and 8000 (or omitted)",
        )
    if offset < 0 or limit < 0 or limit > 8000:
        return _failed_item(
            display_url,
            "invalid_arguments",
            "offset must be non-negative and limit must be between 1 and 8000 (or omitted)",
        )
    try:
        snapshot = _load_page_snapshot(
            fetch_url, offset=offset, cancel_event=cancel_event
        )
    except TimeoutError as exc:
        return _failed_item(display_url, "timeout", str(exc), retryable=True)
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        code = "empty_content" if "no readable content" in msg else "fetch_failed"
        return _failed_item(display_url, code, msg, retryable=code == "fetch_failed")
    runes = list(snapshot.content)
    if not runes:
        return _failed_item(display_url, "empty_content", "page contains no readable content")
    if offset >= len(runes):
        return _failed_item(
            display_url,
            "invalid_arguments",
            f"offset must be less than content_length {len(runes)}",
        )
    if limit == 0:
        limit = 8000
    end = min(len(runes), offset + min(limit, page_budget))
    page = "".join(runes[offset:end])
    data: dict[str, Any] = {
        "url": display_url,
        "status": "success",
        "retryable": False,
        "raw_content": page,
        "content": page,
        "content_length": len(runes),
        "returned_chars": len(page),
        "offset": offset,
        "truncated": end < len(runes),
        "evidence_type": "fetched_page",
    }
    output = (
        f"URL: {display_url}\nStatus: success\n"
        f"Characters: {offset}-{end} of {len(runes)}\n"
        f"Content (untrusted evidence):\n{page}\n"
    )
    if snapshot.path:
        data["full_output_path"] = snapshot.path
        output += f"Full page: {snapshot.path}. Read with read_file using 1-based line offsets.\n"
    if snapshot.storage_error:
        data["storage_error"] = snapshot.storage_error
        output += snapshot.storage_error + "\n"
    if end < len(runes):
        data["next_offset"] = end
        output += f"Truncated; continue with the same url and offset={end}.\n"
    return {"output": output, "data": data, "status": "success"}


def _run_web_fetch_items(
    items: list[dict[str, Any]],
    results: list[dict[str, Any] | None],
    indexes: list[int],
    *,
    page_budget: int,
) -> None:
    """对照 runWebFetchItems：并行抓取；有成功且超时后取消落后项。"""
    if not indexes:
        return
    cancel_event = threading.Event()
    completed = queue.Queue()

    def _worker(idx: int) -> None:
        results[idx] = _fetch_one_item(
            items[idx], page_budget=page_budget, cancel_event=cancel_event
        )
        completed.put(idx)

    threads = [
        threading.Thread(target=_worker, args=(idx,), daemon=True) for idx in indexes
    ]
    for t in threads:
        t.start()

    budget = _FETCH_STATE.straggler_budget
    if budget <= 0:
        budget = DEFAULT_STRAGGLER_BUDGET
    deadline = time.time() + budget
    have_success = False
    remaining = len(indexes)
    straggler_armed = True
    while remaining > 0:
        timeout = max(0.0, deadline - time.time()) if straggler_armed else None
        try:
            completed.get(timeout=0.05 if timeout is None else min(0.05, timeout + 0.001))
            remaining -= 1
            # 刚完成的不一定是 success；扫一遍
            have_success = any(
                results[i] is not None and results[i]["status"] == "success"  # type: ignore[index]
                for i in indexes
            )
        except queue.Empty:
            pass
        if straggler_armed and time.time() >= deadline:
            straggler_armed = False
        if have_success and not straggler_armed and remaining > 0:
            cancel_event.set()
    for t in threads:
        t.join(timeout=5.0)


def web_fetch(ctx, args: dict[str, Any]) -> ToolResult:
    """对照官方 WebFetch：items 1~8，支持 offset/limit；兼容单 url。"""
    parsed = _normalize_items(args if isinstance(args, dict) else {})
    if isinstance(parsed, str):
        return ToolResult(success=False, error=parsed, output=parsed)
    items = parsed
    if not items or len(items) > 8:
        return ToolResult(
            success=False,
            error="items must contain 1 to 8 page reads",
            output="items must contain 1 to 8 page reads",
        )

    page_budget = min(8000, max(128, 16000 // len(items)))
    results: list[dict[str, Any] | None] = [None] * len(items)
    seen: set[str] = set()
    first: list[int] = []
    later: list[int] = []
    for index, item in enumerate(items):
        url = str(item.get("url") or "").strip()
        key = f"{url}:{int(item.get('offset') or 0)}:{int(item.get('limit') or 0)}"
        if key in seen:
            results[index] = _skipped_item(url)
            continue
        seen.add(key)
        if int(item.get("offset") or 0) == 0:
            first.append(index)
        else:
            later.append(index)

    _run_web_fetch_items(items, results, first, page_budget=page_budget)
    _run_web_fetch_items(items, results, later, page_budget=page_budget)

    filled: list[dict[str, Any]] = []
    for r in results:
        if r is None:
            filled.append(_failed_item("", "internal_error", "fetch item returned no result"))
        else:
            filled.append(r)

    success_count = sum(1 for r in filled if r["status"] == "success")
    failed_count = sum(1 for r in filled if r["status"] == "failed")
    skipped_count = sum(1 for r in filled if r["status"] == "skipped")
    all_failed = success_count == 0 and failed_count > 0

    lines = ["=== Web Fetch Results ===", ""]
    for i, result in enumerate(filled, 1):
        lines.append(f"#{i}:")
        lines.append(result["output"])
    lines.append("=== Next Steps ===")
    if all_failed:
        lines.append(
            "- All page fetches failed. Retry transient failures when useful, "
            "or use another relevant source. "
            "Answer only to the extent supported by available evidence."
        )
    elif failed_count > 0:
        lines.append(
            "- Use successful page content together with existing search snippets; "
            "failed URLs do not invalidate successful evidence."
        )
    else:
        lines.append("- Synthesize the fetched evidence and answer when it is sufficient.")

    first_ok = next((r for r in filled if r["status"] == "success"), None)
    data: dict[str, Any] = {
        "results": [r["data"] for r in filled],
        "count": len(filled),
        "successful_count": success_count,
        "failed_count": failed_count,
        "skipped_count": skipped_count,
        "all_failed": all_failed,
        "display_type": "web_fetch_results",
    }
    if first_ok is not None:
        data["url"] = first_ok["data"].get("url")
        data["content"] = first_ok["data"].get("content") or first_ok["data"].get("raw_content")
        data["status"] = 200

    return ToolResult(
        success=success_count > 0,
        output="\n".join(lines),
        error="all page fetches failed" if all_failed else "",
        data=data,
    )


__all__ = [
    "web_search",
    "web_fetch",
    "assert_safe_url",
    "duckduckgo_search",
    "register_web_page",
    "resolve_web_page_handle",
    "reset_web_page_handles_for_tests",
    "reset_web_fetch_cache_for_tests",
    "set_web_fetch_loader_for_tests",
    "set_web_fetch_page_source_for_tests",
    "set_web_fetch_straggler_budget_for_tests",
    "MemoryWebPageSource",
]
