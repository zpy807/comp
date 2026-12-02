"""远程模型 HTTP 调用辅助。"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Iterator


def _request_headers(
    *,
    api_key: str = "",
    headers: dict[str, str] | None = None,
    accept: str = "application/json",
) -> dict[str, str]:
    req_headers = {"Content-Type": "application/json", "Accept": accept}
    if api_key:
        req_headers["Authorization"] = f"Bearer {api_key}"
    if headers:
        for k, v in headers.items():
            lk = k.lower()
            if lk in ("authorization", "api-key", "content-type", "accept"):
                continue
            req_headers[k] = v
    return req_headers


def post_json(
    url: str,
    body: dict[str, Any],
    *,
    api_key: str = "",
    headers: dict[str, str] | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers=_request_headers(api_key=api_key, headers=headers),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {e.code}: {detail[:500]}") from e


def iter_sse_json(
    url: str,
    body: dict[str, Any],
    *,
    api_key: str = "",
    headers: dict[str, str] | None = None,
    timeout: float = 120.0,
) -> Iterator[dict[str, Any]]:
    """读 OpenAI 兼容 SSE：每行 data: {...}，[DONE] 结束。"""
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers=_request_headers(
            api_key=api_key, headers=headers, accept="text/event-stream"
        ),
        method="POST",
    )
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {e.code}: {detail[:500]}") from e
    with resp:
        while True:
            raw = resp.readline()
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").strip()
            if not line or line.startswith(":"):
                continue
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                yield json.loads(payload)
            except json.JSONDecodeError:
                continue
