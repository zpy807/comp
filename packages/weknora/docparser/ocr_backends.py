"""OCR / VLM 可插拔后端。"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from weknora.docreader.app_env import APP_ENV


def caption_image_b64(b64: str, prompt: str = "") -> str:
    endpoint = os.environ.get("WEKNORA_VLM_CAPTION_URL", "")
    if not endpoint:
        return ""
    return _post_vision(endpoint, b64, prompt or "Describe the image briefly.")


def ocr_image_b64(b64: str, prompt: str = "", *, prefer_cloud: bool = False) -> str:
    local = os.environ.get("WEKNORA_PADDLEOCR_VL_URL") or os.environ.get(
        "PADDLEOCR_VL_ENDPOINT", ""
    )
    cloud = os.environ.get("WEKNORA_PADDLEOCR_VL_CLOUD_URL", "")
    order = [(cloud, True), (local, False)] if prefer_cloud else [(local, False), (cloud, True)]
    for endpoint, is_cloud in order:
        if not endpoint:
            continue
        text = _paddle_ocr(endpoint, b64, cloud=is_cloud)
        if text:
            return text
    _ = prompt
    return ""


def _paddle_ocr(endpoint: str, b64: str, *, cloud: bool) -> str:
    url = endpoint.rstrip("/") + ("/ocr" if not endpoint.endswith("/ocr") else "")
    payload = json.dumps({"image": b64}).encode("utf-8")
    timeout = (
        APP_ENV.paddleocr_vl_cloud_timeout_sec if cloud else APP_ENV.paddleocr_vl_timeout_sec
    )
    req = urllib.request.Request(
        url, data=payload, headers={"Content-Type": "application/json"}, method="POST"
    )
    api_key = os.environ.get("WEKNORA_PADDLEOCR_VL_API_KEY", "")
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if isinstance(data, dict):
            return data.get("text") or data.get("result") or ""
        return str(data)
    except Exception:
        return ""


def _post_vision(endpoint: str, b64: str, prompt: str) -> str:
    payload = json.dumps({"image": b64, "prompt": prompt}).encode("utf-8")
    req = urllib.request.Request(
        endpoint, data=payload, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if isinstance(data, dict):
            return data.get("text") or data.get("caption") or ""
        return str(data)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return ""
