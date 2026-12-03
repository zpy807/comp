"""对照 chat_pipeline/web_fetch.go：重排后的联网结果抓取全文替换摘要。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable

from weknora.chat_pipeline.errors import PluginError
from weknora.chat_pipeline.types import ChatManage, EventType

_WEB_FETCH_MAX_RUNES = 8000
_PIPELINE_REMOTE_FETCH_TIMEOUT = 15.0


def _result_fetch_url(row: dict[str, Any]) -> str:
    """对照 web_fetch：id / url / link。"""
    for key in ("url", "link", "id"):
        val = str(row.get(key) or "").strip()
        if val.startswith("http://") or val.startswith("https://"):
            return val
    return ""


def _local_fetch(url: str, *, timeout: float = _PIPELINE_REMOTE_FETCH_TIMEOUT) -> str:
    """对照 LocalFetcher：SSRF 检查后 HTTP 拉页 + 粗提正文。"""
    from weknora.agent.tools.web import _http_get, _strip_html
    from weknora.docreader.utils.ssrf import is_ssrf_safe_url
    import re

    safe, reason = is_ssrf_safe_url(url)
    if not safe:
        raise ValueError(f"url rejected by ssrf policy: {reason}")
    _status, _final, text = _http_get(url, timeout=timeout)
    body = text
    m = re.search(r"<body[^>]*>(.*)</body>", text, re.I | re.S)
    if m:
        body = m.group(1)
    body = _strip_html(body)
    body = re.sub(r"\s+\n", "\n", body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    return body


def _page_fetch_fn(
    provider_id: str,
    override: Callable[[str], str] | None,
    *,
    web_search: Any = None,
) -> Callable[[str], str]:
    """对照 pageFetcher：有 provider 则 Resolve；失败或未配置则本地 reader。"""
    if override is not None:
        return override
    pid = (provider_id or "").strip()
    if not pid:
        return _local_fetch
    try:
        from weknora.services.web_search import get_web_search_service

        svc = web_search or get_web_search_service()
        client = svc.Resolve(pid)

        def _via_provider(url: str) -> str:
            return client.Fetch(url)

        return _via_provider
    except Exception:
        # 官方：provider 不可用时打 Warn，改用 LocalFetcher
        return _local_fetch


def _truncate_runes(text: str, max_runes: int = _WEB_FETCH_MAX_RUNES) -> str:
    if len(text) <= max_runes:
        return text
    # Python str 已按码点；与官方按 rune 截断一致
    return text[:max_runes] + "\n...(truncated)"


class PluginWebFetch:
    def __init__(
        self,
        fetch_fn: Callable[[str], str] | None = None,
        web_search: Any = None,
    ) -> None:
        # 测试可注入；默认走 WebSearchService 注册表，失败再本地拉页
        self._fetch_fn = fetch_fn
        self._web_search = web_search

    def activation_events(self) -> list[str]:
        return [EventType.WEB_FETCH]

    def on_event(
        self,
        event_type: str,
        chat: ChatManage,
        next_fn: Callable[[], PluginError | None],
        *,
        session: Any = None,
        retrieve: Any = None,
    ) -> PluginError | None:
        _ = event_type, session, retrieve
        if not chat.web_fetch_enabled or not chat.web_search_enabled:
            return next_fn()

        top_n = int(chat.web_fetch_top_n or 0)
        if top_n <= 0:
            top_n = 3

        web_results: list[dict[str, Any]] = []
        for r in chat.rerank_result or []:
            src = str(r.get("knowledge_source") or "").lower()
            if src == "web_search":
                web_results.append(r)
                if len(web_results) >= top_n:
                    break
        if not web_results:
            return next_fn()

        fetch = _page_fetch_fn(
            chat.web_search_provider_id,
            self._fetch_fn,
            web_search=self._web_search,
        )
        fetched: dict[int, str] = {}

        def _one(idx: int, url: str) -> tuple[int, str]:
            if not url:
                return idx, ""
            try:
                return idx, fetch(url) or ""
            except Exception:
                return idx, ""

        with ThreadPoolExecutor(max_workers=min(4, len(web_results))) as pool:
            futs = [
                pool.submit(_one, i, _result_fetch_url(r))
                for i, r in enumerate(web_results)
            ]
            for fut in as_completed(futs):
                idx, content = fut.result()
                if content:
                    fetched[idx] = _truncate_runes(content)

        for idx, content in fetched.items():
            web_results[idx]["content"] = content
        return next_fn()