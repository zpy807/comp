"""RagbaseCloud 签名文档解析（对齐 Go ragbasecloud_http_reader.go）。"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import random
import string
import time
import urllib.error
import urllib.request
import uuid
from typing import Any
from urllib.parse import quote

from ragbase.docreader.app_env import APP_ENV
from ragbase.docreader.models import Document
from ragbase.docparser.source_blocks import source_blocks_from_wire

RAGBASE_CLOUD_READER_BASE = "https://ragbase.weixin.qq.com/api/v1/doc"
RAGBASE_CLOUD_ENGINE = "ragbasecloud"
_MAX_JSON_RESPONSE = 16 << 20
_MAX_RESULT_RESPONSE = 512 << 20
_NONCE_CHARS = string.ascii_letters + string.digits


def ragbasecloud_available(cfg: dict[str, Any] | None = None) -> tuple[bool, str]:
    cfg = cfg or {}
    app_id = (
        cfg.get("ragbasecloud_app_id")
        or os.environ.get("RAGBASE_RAGBASECLOUD_APP_ID")
        or ""
    ).strip()
    if not app_id:
        return False, "Ragbase Cloud credentials not configured. Go to Settings → Ragbase Cloud to set up."
    return True, ""


def parse_ragbasecloud(
    content: bytes,
    file_name: str,
    *,
    file_type: str = "",
    cfg: dict[str, Any] | None = None,
    url: str = "",
    title: str = "",
    request_id: str = "",
) -> Document:
    cfg = cfg or {}
    app_id = (
        cfg.get("ragbasecloud_app_id")
        or os.environ.get("RAGBASE_RAGBASECLOUD_APP_ID")
        or ""
    ).strip()
    api_key = (
        cfg.get("ragbasecloud_api_key")
        or cfg.get("ragbasecloud_app_secret")
        or os.environ.get("RAGBASE_RAGBASECLOUD_API_KEY")
        or os.environ.get("RAGBASE_RAGBASECLOUD_APP_SECRET")
        or ""
    ).strip()
    if not app_id or not api_key:
        raise RuntimeError("RagbaseCloud appID/apiKey is required")
    reader = RagbaseCloudSignedDocumentReader(app_id, api_key)
    return reader.read(
        content,
        file_name,
        file_type=file_type,
        url=url,
        title=title,
        request_id=request_id,
        parser_engine=cfg.get("parser_engine") or "",
        parser_engine_overrides={
            str(k): str(v)
            for k, v in (cfg.get("parser_engine_overrides") or {}).items()
        },
    )


class RagbaseCloudSignedDocumentReader:
    def __init__(self, app_id: str, api_key: str):
        if not app_id:
            raise ValueError("RagbaseCloud appID is required")
        if not api_key:
            raise ValueError("RagbaseCloud apiKey is required")
        self.app_id = app_id
        self.api_key = api_key
        self.initial_poll_interval = 0.5
        self.max_poll_interval = 10.0
        self.poll_timeout = float(APP_ENV.ragbasecloud_timeout_sec)

    def list_engines(self) -> list[dict]:
        return [
            {
                "name": RAGBASE_CLOUD_ENGINE,
                "description": "RagbaseCloud signed docreader",
                "file_types": [
                    "docx",
                    "doc",
                    "pdf",
                    "md",
                    "markdown",
                    "xlsx",
                    "xls",
                    "pptx",
                    "ppt",
                ],
                "available": True,
                "unavailable_reason": "",
            }
        ]

    def read(
        self,
        content: bytes,
        file_name: str,
        *,
        file_type: str = "",
        url: str = "",
        title: str = "",
        request_id: str = "",
        parser_engine: str = "",
        parser_engine_overrides: dict[str, str] | None = None,
    ) -> Document:
        body: dict[str, Any] = {
            "file_name": file_name,
            "file_type": file_type,
            "url": url,
            "title": title,
            "request_id": request_id or str(uuid.uuid4()),
            "config": {
                "parser_engine": parser_engine,
                "parser_engine_overrides": parser_engine_overrides or {},
            },
        }
        if content:
            body["file_content"] = base64.b64encode(content).decode("ascii")
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = self._signed_request("POST", RAGBASE_CLOUD_READER_BASE + "/reader", raw)
        with urllib.request.urlopen(req, timeout=max(self.poll_timeout, 60)) as resp:
            if resp.status not in (200, 202):
                preview = resp.read(2048).decode("utf-8", errors="replace")
                raise RuntimeError(f"http read status {resp.status}: {preview}")
            submit = json.loads(_read_capped(resp, _MAX_JSON_RESPONSE))
        task_id = (submit.get("task_id") or "").strip()
        if not task_id:
            raise RuntimeError("ragbasecloud docreader submit response missing task_id")
        return self._poll_task_result(task_id)

    def preprocess_image(self, _data: bytes) -> tuple[bytes | None, bool]:
        """云端不提供矫直；fallback=True 表示调用方继续用原图。"""
        return None, True

    def _poll_task_result(self, task_id: str) -> Document:
        status_url = f"{RAGBASE_CLOUD_READER_BASE}/{task_id}"
        deadline = time.time() + self.poll_timeout
        interval = self.initial_poll_interval
        while True:
            if time.time() > deadline:
                raise TimeoutError(f"ragbasecloud poll task_id={task_id} timeout")
            req = self._signed_request("GET", status_url, b"{}")
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    if resp.status != 200:
                        preview = resp.read(2048).decode("utf-8", errors="replace")
                        raise RuntimeError(f"http poll task status {resp.status}: {preview}")
                    task = json.loads(_read_capped(resp, _MAX_RESULT_RESPONSE))
            except urllib.error.HTTPError as e:
                preview = e.read(2048).decode("utf-8", errors="replace")
                raise RuntimeError(f"http poll task status {e.code}: {preview}") from e
            status = (task.get("status") or "").lower()
            if status == "completed":
                result = task.get("result") or {}
                return _document_from_http_result(result)
            if status == "failed":
                err = task.get("error") or task.get("message") or "unknown"
                raise RuntimeError(f"ragbasecloud docreader task failed: {err}")
            if status == "cancelled":
                err = task.get("error") or "cancelled"
                raise RuntimeError(f"ragbasecloud docreader task cancelled: {err}")
            time.sleep(interval)
            interval = min(interval * 1.5, self.max_poll_interval)

    def _signed_request(self, method: str, url: str, body: bytes | None) -> urllib.request.Request:
        payload = body if body is not None else b"{}"
        if not payload:
            payload = b"{}"
        request_id = str(uuid.uuid4())
        headers = sign(self.app_id, self.api_key, request_id, payload.decode("utf-8"))
        headers["Content-Type"] = "application/json"
        # GET 轮询也按 "{}" 签名，但不带 body（对齐 Go：读状态用 GET）
        data = None if method.upper() == "GET" else payload
        return urllib.request.Request(url, data=data, headers=headers, method=method)

def sign(app_id: str, api_key: str, request_id: str, body_json: str) -> dict[str, str]:
    """对齐 Go models/utils.Sign。"""
    timestamp = str(int(time.time()))
    nonce = "".join(random.choice(_NONCE_CHARS) for _ in range(16))
    body_for_hash = body_json or "{}"
    body_md5 = _md5_hex(body_for_hash)
    params = {
        "x-appid": app_id,
        "x-api-key": api_key,
        "x-request-id": request_id,
        "x-timestamp": timestamp,
        "x-nonce": nonce,
        "body": body_md5,
    }
    parts = [
        f"{_rfc3986_encode(k)}={_rfc3986_encode(params[k])}"
        for k in sorted(params)
    ]
    signature = _md5_hex("&".join(parts))
    return {
        "X-APPID": app_id,
        "X-API-Key": api_key,
        "X-Request-ID": request_id,
        "X-Timestamp": timestamp,
        "X-Nonce": nonce,
        "X-Signature": signature,
    }


def _document_from_http_result(resp: dict) -> Document:
    md = resp.get("markdown_content") or ""
    images: dict[str, str] = {}
    for ref in resp.get("image_refs") or []:
        data = ref.get("image_data")
        original = ref.get("original_ref") or ref.get("filename") or ""
        if not original:
            continue
        if isinstance(data, str) and data:
            try:
                raw = base64.b64decode(data)
                images[original] = base64.b64encode(raw).decode("ascii")
            except Exception:
                continue
        elif isinstance(data, (bytes, bytearray)) and data:
            images[original] = base64.b64encode(bytes(data)).decode("ascii")
    blocks = source_blocks_from_wire(resp.get("source_blocks") or [])
    meta = dict(resp.get("metadata") or {})
    meta["engine"] = RAGBASE_CLOUD_ENGINE
    if resp.get("error"):
        meta["error"] = resp["error"]
    return Document(content=md, images=images, source_blocks=blocks, metadata=meta)


def _md5_hex(s: str) -> str:
    return hashlib.md5(s.encode("utf-8")).hexdigest()


def _rfc3986_encode(s: str) -> str:
    return quote(s, safe="-_.~")


def _read_capped(resp, limit: int) -> bytes:
    data = resp.read(limit + 1)
    if len(data) > limit:
        raise RuntimeError(f"response exceeds {limit} bytes")
    return data
