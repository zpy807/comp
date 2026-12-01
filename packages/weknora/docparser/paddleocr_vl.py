"""PaddleOCR-VL 自建 / 云端文档解析（对齐 Go paddleocr_vl_*，走 layout-parsing / jobs，不是单图 OCR stub）。"""

from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from weknora.docreader.app_env import APP_ENV
from weknora.docreader.models import Document
from weknora.docreader.utils.ssrf import is_ssrf_safe_url
from weknora.docparser.html_table_normalizer import normalize_html_tables
from weknora.docparser.markdown_images import (
    ensure_original_image_ref,
    match_image_refs,
)
from weknora.docparser.mineru_layout import is_image_format
from weknora.docparser.zip_limits import MAX_RESULT_PACKAGE_BYTES, read_stream_capped
from weknora.sourceloc import Unit, align
from weknora.sourceloc.types import SOURCE_LOCATOR_PDF

_HTML_TAG_RE = re.compile(r"<[^>]+>")

_CLOUD_DEFAULT_BASE = "https://paddleocr.aistudio-app.com/api/v2/ocr/jobs"
_CLOUD_DEFAULT_MODEL = "PaddleOCR-VL-1.6"
_B64_DATA_URI = re.compile(r"^data:image/(\w+);base64,(.+)$", re.I)


def paddle_available(cfg: dict[str, Any] | None = None, *, cloud: bool = False) -> tuple[bool, str]:
    cfg = cfg or {}
    if cloud:
        token = (
            cfg.get("paddleocr_vl_cloud_token")
            or os.environ.get("WEKNORA_PADDLEOCR_VL_CLOUD_TOKEN")
            or ""
        ).strip()
        if not token:
            return False, "未配置 PaddleOCR-VL Cloud Token"
        return True, ""
    endpoint = _endpoint(cfg)
    if not endpoint:
        return False, "未配置 PaddleOCR-VL endpoint"
    if not _ssrf_ok(endpoint):
        return False, "PaddleOCR-VL 端点未通过 SSRF 校验"
    code, _ = _get(endpoint.rstrip("/") + "/layout-parsing", timeout=5)
    if code >= 500:
        return False, f"PaddleOCR-VL 服务返回状态 {code}"
    return True, ""


def parse_paddleocr_vl(
    content: bytes,
    file_name: str,
    *,
    file_type: str = "",
    cfg: dict[str, Any] | None = None,
    cloud: bool = False,
) -> Document:
    cfg = cfg or {}
    if cloud:
        return _parse_cloud(content, file_name, file_type, cfg)
    return _parse_local(content, file_name, file_type, cfg)


def _parse_local(content: bytes, file_name: str, file_type: str, cfg: dict) -> Document:
    endpoint = _endpoint(cfg)
    if not endpoint:
        raise RuntimeError("PaddleOCR-VL endpoint is not configured")
    if not _ssrf_ok(endpoint):
        raise RuntimeError("PaddleOCR-VL endpoint blocked by SSRF policy")
    if not content:
        raise RuntimeError("no file content provided")
    use_seal = _bool(cfg.get("paddleocr_vl_use_seal_recognition"), True)
    use_chart = _bool(cfg.get("paddleocr_vl_use_chart_recognition"), False)
    payload = _recognition_params(use_seal, use_chart)
    payload["file"] = base64.b64encode(content).decode("ascii")
    payload["fileType"] = 0 if _is_pdf(file_name, file_type) else 1
    payload["visualize"] = False
    timeout = APP_ENV.paddleocr_vl_timeout_sec
    code, body = _post_json(endpoint.rstrip("/") + "/layout-parsing", payload, timeout=timeout)
    if code != 200:
        raise RuntimeError(f"PaddleOCR-VL API status {code}: {body[:500]}")
    data = json.loads(body)
    if data.get("errorCode", 0) not in (0, None):
        raise RuntimeError(f"PaddleOCR-VL error {data.get('errorCode')}: {data.get('errorMsg')}")
    pages = ((data.get("result") or {}).get("layoutParsingResults")) or []
    if not pages:
        return Document(content="", metadata={"engine": "paddleocr_vl"})
    texts: list[str] = []
    images_b64: dict[str, str] = {}
    units: list[Unit] = []
    for i, page in enumerate(pages):
        md = (page.get("markdown") or {})
        t = (md.get("text") or "").strip()
        if t:
            texts.append(md.get("text") or "")
        for path, val in (md.get("images") or {}).items():
            images_b64.setdefault(path, val)
        units.extend(paddleocr_vl_page_units(i + 1, page))
    md_content = normalize_html_tables("\n\n".join(texts))
    images = _process_inline_images(md_content, images_b64)
    md_content, images = ensure_original_image_ref(
        file_name=file_name, file_type=file_type, content=content, md=md_content, images=images
    )
    blocks = paddleocr_vl_source_blocks(md_content, units, file_type or Path(file_name).suffix)
    return Document(
        content=md_content,
        images=images,
        source_blocks=blocks,
        metadata={"engine": "paddleocr_vl"},
    )


def _parse_cloud(content: bytes, file_name: str, file_type: str, cfg: dict) -> Document:
    token = (
        cfg.get("paddleocr_vl_cloud_token")
        or os.environ.get("WEKNORA_PADDLEOCR_VL_CLOUD_TOKEN")
        or ""
    ).strip()
    if not token:
        raise RuntimeError("PaddleOCR-VL Cloud token is not configured")
    base = (
        cfg.get("paddleocr_vl_cloud_endpoint")
        or cfg.get("paddleocr_vl_cloud_base_url")
        or os.environ.get("WEKNORA_PADDLEOCR_VL_CLOUD_URL")
        or _CLOUD_DEFAULT_BASE
    ).rstrip("/")
    if not _ssrf_ok(base):
        raise RuntimeError("PaddleOCR-VL Cloud base URL blocked by SSRF policy")
    model = cfg.get("paddleocr_vl_cloud_model") or _CLOUD_DEFAULT_MODEL
    use_seal = _bool(cfg.get("paddleocr_vl_cloud_use_seal_recognition"), True)
    use_chart = _bool(cfg.get("paddleocr_vl_cloud_use_chart_recognition"), False)
    job_id = _cloud_submit(base, token, content, file_name, file_type, model, use_seal, use_chart)
    jsonl_url = _cloud_poll(base, token, job_id)
    md_content, image_urls, units = _cloud_fetch_results(jsonl_url)
    md_content = normalize_html_tables(md_content)
    images = _download_images(md_content, image_urls)
    md_content, images = ensure_original_image_ref(
        file_name=file_name, file_type=file_type, content=content, md=md_content, images=images
    )
    blocks = paddleocr_vl_source_blocks(md_content, units, file_type or Path(file_name).suffix)
    return Document(
        content=md_content,
        images=images,
        source_blocks=blocks,
        metadata={"engine": "paddleocr_vl_cloud"},
    )


def _recognition_params(use_seal: bool, use_chart: bool) -> dict[str, Any]:
    return {
        "markdownIgnoreLabels": [
            "header",
            "header_image",
            "footer",
            "footer_image",
            "number",
            "footnote",
            "aside_text",
        ],
        "useDocOrientationClassify": False,
        "useDocUnwarping": False,
        "useLayoutDetection": True,
        "useChartRecognition": use_chart,
        "useSealRecognition": use_seal,
        "useOcrForImageBlock": False,
        "mergeTables": True,
        "relevelTitles": True,
        "restructurePages": True,
        "layoutShapeMode": "auto",
        "promptLabel": "ocr",
        "layoutNms": True,
        "repetitionPenalty": 1,
        "temperature": 0,
        "topP": 1,
        "minPixels": 147384,
        "maxPixels": 2822400,
    }


def _cloud_submit(
    base: str,
    token: str,
    content: bytes,
    file_name: str,
    file_type: str,
    model: str,
    use_seal: bool,
    use_chart: bool,
) -> str:
    name = file_name or f"document.{(file_type or 'pdf').lstrip('.')}"
    optional = json.dumps(_recognition_params(use_seal, use_chart))
    boundary = "----weknoraPaddle"
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n{model}\r\n"
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"optionalPayload\"\r\n\r\n{optional}\r\n"
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{Path(name).name}\"\r\n"
        f"Content-Type: application/octet-stream\r\n\r\n"
    ).encode() + content + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        base,
        data=body,
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    timeout = APP_ENV.paddleocr_vl_cloud_timeout_sec
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    data = json.loads(raw)
    job_id = ((data.get("data") or {}).get("jobId")) or ""
    if not job_id:
        raise RuntimeError(f"API returned no jobId: {raw[:500]}")
    return job_id


def _cloud_poll(base: str, token: str, job_id: str) -> str:
    deadline = time.time() + APP_ENV.paddleocr_vl_cloud_timeout_sec
    while time.time() < deadline:
        code, body = _get(f"{base}/{job_id}", timeout=30, auth=f"bearer {token}")
        if code != 200:
            time.sleep(5)
            continue
        data = json.loads(body)
        state = str(((data.get("data") or {}).get("state") or "")).lower()
        if state == "done":
            url = (((data.get("data") or {}).get("resultUrl") or {}).get("jsonUrl")) or ""
            if not url:
                raise RuntimeError("state=done but no jsonUrl")
            return url
        if state == "failed":
            raise RuntimeError(f"task failed: {(data.get('data') or {}).get('errorMsg')}")
        time.sleep(5)
    raise RuntimeError("PaddleOCR-VL Cloud task timed out")


def _cloud_fetch_results(jsonl_url: str) -> tuple[str, dict[str, str], list[Unit]]:
    if not _ssrf_ok(jsonl_url):
        raise RuntimeError("jsonl URL blocked by SSRF check")
    raw = _get_bytes(jsonl_url)
    texts: list[str] = []
    images: dict[str, str] = {}
    units: list[Unit] = []
    page_no = 0
    for line in raw.decode("utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            parsed = json.loads(line)
        except Exception:
            continue
        for page in ((parsed.get("result") or {}).get("layoutParsingResults")) or []:
            page_no += 1
            md = page.get("markdown") or {}
            t = (md.get("text") or "").strip()
            if t:
                texts.append(md.get("text") or "")
            for path, u in (md.get("images") or {}).items():
                images.setdefault(path, u)
            units.extend(paddleocr_vl_page_units(page_no, page))
    return "\n\n".join(texts), images, units


def _download_images(md: str, images_url: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for ipath, url in (images_url or {}).items():
        matched = match_image_refs(md, ipath)
        if not matched:
            continue
        if not _ssrf_ok(url):
            continue
        try:
            data = _get_bytes(url, limit=32 << 20)
        except Exception:
            continue
        b64 = base64.b64encode(data).decode("ascii")
        for ref in matched:
            out[ref] = b64
    return out


def _process_inline_images(md: str, images_b64: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for ipath, b64_str in (images_b64 or {}).items():
        matched = match_image_refs(md, ipath)
        if not matched:
            continue
        m = _B64_DATA_URI.match(b64_str or "")
        raw_b64 = m.group(2) if m else b64_str
        try:
            raw = base64.b64decode(raw_b64)
        except Exception:
            continue
        encoded = base64.b64encode(raw).decode("ascii")
        for ref in matched:
            out[ref] = encoded
    return out


def paddleocr_vl_page_units(page_number: int, page: dict) -> list[Unit]:
    """一页的布局块；没有 prunedResult 时退回按段落挂页码。"""
    page_only = {"type": SOURCE_LOCATOR_PDF, "page": page_number}
    pruned = page.get("prunedResult")
    layout = pruned if isinstance(pruned, dict) else None
    if layout is None and isinstance(pruned, str) and pruned.strip():
        try:
            layout = json.loads(pruned)
        except Exception:
            layout = None
    if (
        isinstance(layout, dict)
        and float(layout.get("width") or 0) > 0
        and float(layout.get("height") or 0) > 0
        and layout.get("parsing_res_list")
    ):
        width = float(layout["width"])
        height = float(layout["height"])
        units: list[Unit] = []
        for b in layout.get("parsing_res_list") or []:
            loc = dict(page_only)
            bbox = b.get("block_bbox") or []
            if (
                isinstance(bbox, list)
                and len(bbox) == 4
                and float(bbox[2]) > float(bbox[0])
                and float(bbox[3]) > float(bbox[1])
            ):
                loc["bbox"] = [
                    _clamp_unit(float(bbox[0]) / width),
                    _clamp_unit(float(bbox[1]) / height),
                    _clamp_unit(float(bbox[2]) / width),
                    _clamp_unit(float(bbox[3]) / height),
                ]
            text = _HTML_TAG_RE.sub(" ", b.get("block_content") or "")
            units.append(Unit(text=text, locator=loc))
        return units
    units = []
    md_text = ((page.get("markdown") or {}).get("text")) or ""
    for para in md_text.split("\n\n"):
        if para.strip():
            units.append(Unit(text=para, locator=dict(page_only)))
    return units


def paddleocr_vl_source_blocks(markdown: str, units: list[Unit], file_type: str) -> list[dict]:
    ft = (file_type or "").lower().lstrip(".")
    if ft != "pdf" and not is_image_format(ft):
        return []
    return align(markdown, units)


def _clamp_unit(v: float) -> float:
    if v < 0:
        return 0.0
    if v > 1:
        return 1.0
    return v


def _endpoint(cfg: dict | None) -> str:
    cfg = cfg or {}
    return (
        cfg.get("paddleocr_vl_endpoint")
        or os.environ.get("WEKNORA_PADDLEOCR_VL_URL")
        or os.environ.get("PADDLEOCR_VL_ENDPOINT")
        or ""
    )


def _is_pdf(file_name: str, file_type: str) -> bool:
    ft = (file_type or "").lower().lstrip(".")
    if not ft:
        ft = Path(file_name or "").suffix.lstrip(".").lower()
    return ft == "pdf"


def _bool(val, default: bool) -> bool:
    if val is None or val == "":
        return default
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() in ("1", "true", "yes", "on")


def _ssrf_ok(url: str) -> bool:
    # 自建服务常在内网；默认放行私网，公网仍走 SSRF 策略
    if os.environ.get("WEKNORA_PADDLE_SSRF_CHECK", "1").lower() in ("0", "false", "no"):
        return True
    from urllib.parse import urlparse
    import ipaddress

    host = (urlparse(url).hostname or "").lower()
    if host.endswith("aistudio-app.com") or host.endswith("mineru.net"):
        return True
    if host in ("localhost",) or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback:
            return True
    except ValueError:
        pass
    safe, _ = is_ssrf_safe_url(url)
    return bool(safe)


def _get(url: str, *, timeout: float, auth: str = "") -> tuple[int, str]:
    req = urllib.request.Request(url, method="GET")
    if auth:
        req.add_header("Authorization", auth)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")
    except Exception as e:
        return 599, str(e)


def _get_bytes(url: str, limit: int = MAX_RESULT_PACKAGE_BYTES) -> bytes:
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=120) as resp:
        return read_stream_capped(resp, limit)


def _post_json(url: str, payload: dict, *, timeout: float = 30) -> tuple[int, str]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")
