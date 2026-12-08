"""MinerU / MinerU Cloud HTTP 客户端（对齐 Go mineru_*）。"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ragbase.docreader.app_env import APP_ENV
from ragbase.docreader.models import Document
from ragbase.docreader.utils.ssrf import is_ssrf_safe_url
from ragbase.docparser.markdown_images import (
    ensure_original_image_ref,
    match_image_refs,
    normalize_mineru_markdown,
)
from ragbase.docparser.mineru_layout import (
    attach_mineru_image_locators,
    content_list_from_zip,
    mineru_source_blocks,
)
from ragbase.docparser.result_zip import extract_markdown_zip
from ragbase.docparser.zip_limits import (
    MAX_RESULT_PACKAGE_BYTES,
    read_stream_capped,
)

_B64_DATA_URI = re.compile(r"^data:image/(\w+);base64,(.+)$", re.I)
_V1_TIERS = {"flash", "basic", "standard", "advanced"}


def mineru_available(cfg: dict[str, Any] | None = None) -> tuple[bool, str]:
    endpoint = _endpoint(cfg)
    if not endpoint:
        return False, "未配置 mineru_endpoint"
    if not _ssrf_ok(endpoint):
        return False, "MinerU URL blocked by SSRF check"
    api_key = _api_key(cfg)
    try:
        protocol = _detect_protocol(endpoint, api_key)
    except Exception as exc:
        return False, f"MinerU 服务不可用: {exc}"
    if protocol == "legacy":
        code, _ = _get(endpoint.rstrip("/") + "/docs", timeout=5, api_key=api_key)
        if code >= 400:
            return False, f"MinerU 服务返回状态 {code}"
        return True, ""
    probe = (
        endpoint.rstrip("/") + "/v1/usage"
        if protocol == "tasks"
        else endpoint.rstrip("/") + "/v1/parse/jobs?limit=1"
    )
    code, _ = _get(probe, timeout=5, api_key=api_key)
    if code == 401:
        return False, "MinerU 服务已启用鉴权，请配置 API Key" if not api_key else "MinerU API Key 无效"
    if code != 200:
        return False, f"MinerU 鉴权检查返回状态 {code}"
    return True, ""


def parse_mineru(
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
    endpoint = _endpoint(cfg)
    if not endpoint:
        raise RuntimeError("mineru_endpoint not configured")
    if not _ssrf_ok(endpoint):
        raise RuntimeError("MinerU URL blocked by SSRF check")
    api_key = _api_key(cfg)
    protocol = _detect_protocol(endpoint, api_key)
    if protocol == "legacy":
        return _parse_legacy(endpoint, content, file_name, file_type, cfg, api_key)
    if protocol == "tasks":
        return _parse_tasks(endpoint, content, file_name, file_type, cfg, api_key)
    return _parse_v1_jobs(endpoint, content, file_name, file_type, cfg, api_key)


# --- protocol ---


def _detect_protocol(endpoint: str, api_key: str) -> str:
    code, body = _get(endpoint.rstrip("/") + "/v1/health", timeout=5, api_key=api_key)
    if code in (404, 405):
        return "legacy"
    if code == 401:
        if not api_key:
            raise RuntimeError("MinerU service requires authentication, please configure API key")
        raise RuntimeError(f"MinerU authentication failed (status 401): {body[:300]}")
    if code != 200:
        raise RuntimeError(f"MinerU /v1/health status {code}: {body[:300]}")
    try:
        health = json.loads(body)
    except Exception as exc:
        raise RuntimeError(f"unexpected /v1/health response: {body[:300]}") from exc
    if health.get("status") != "ok":
        raise RuntimeError(f"unexpected /v1/health response: {body[:300]}")
    features = (health.get("features") or {}).get("task_output_formats")
    if features is not None:
        return "tasks"
    version = str(health.get("version") or "").lstrip("v")
    parts = version.split(".")
    if len(parts) >= 2:
        try:
            major, minor = int(parts[0]), int(parts[1])
            if major == 4 and minor >= 1:
                return "tasks"
        except ValueError:
            pass
    return "v1"


# --- V1 Jobs ---


def _parse_v1_jobs(
    endpoint: str, content: bytes, file_name: str, file_type: str, cfg: dict, api_key: str
) -> Document:
    base = endpoint.rstrip("/")
    upload_name = _upload_file_name(file_name, file_type)
    file_id = _v1_upload(base, content, upload_name, api_key)
    job_payload: dict[str, Any] = {
        "files": [{"source": {"type": "file_id", "file_id": file_id}}],
        "output_formats": ["zip"],
    }
    tier = _resolve_tier(cfg.get("mineru_tier"))
    if tier:
        job_payload["tier"] = tier
    ocr = cfg.get("mineru_parse_method") or "auto"
    if ocr:
        job_payload["ocr_mode"] = ocr
    code, body = _post_json(base + "/v1/parse/jobs", job_payload, api_key=api_key, timeout=30)
    if code >= 400:
        raise RuntimeError(f"mineru job create failed: {body}")
    job = json.loads(body)
    job_id = job.get("job_id") or job.get("id") or (job.get("data") or {}).get("id")
    if not job_id:
        raise RuntimeError("response has no job_id")
    deadline = time.time() + APP_ENV.mineru_timeout_sec
    sleep = 2.0
    while time.time() < deadline:
        st_code, st_body = _get(base + f"/v1/parse/jobs/{job_id}", timeout=30, api_key=api_key)
        if st_code >= 400:
            raise RuntimeError(f"mineru poll failed: {st_body}")
        st = json.loads(st_body)
        status = (st.get("status") or "").lower()
        if status in ("completed", "partial", "failed", "canceled"):
            if status != "completed":
                raise RuntimeError(f"mineru job {status}: {st_body[:500]}")
            zip_id = _zip_file_id(st)
            if not zip_id:
                raise RuntimeError("parse job completed without zip output")
            zip_data = _download_file_bytes(base, zip_id, api_key)
            md, images = extract_markdown_zip(zip_data, log_label="MinerU")
            cl = content_list_from_zip(zip_data)
            return _finalize_doc(
                md, images, content, file_name, file_type, engine="mineru", content_list=cl
            )
        time.sleep(sleep)
        sleep = min(sleep * 1.5, 30)
    try:
        _delete(base + f"/v1/parse/jobs/{job_id}", api_key=api_key)
    except Exception:
        pass
    raise RuntimeError("mineru job timeout")


def _v1_upload(base: str, content: bytes, file_name: str, api_key: str) -> str:
    code, body = _post_json(
        base + "/v1/uploads",
        {
            "filename": file_name,
            "bytes": len(content),
            "mime_type": _mime_for_name(file_name),
            "purpose": "parse",
            "sha256sum": _sha256(content),
        },
        api_key=api_key,
        timeout=30,
    )
    if code >= 400:
        raise RuntimeError(f"mineru upload init failed: {body}")
    up = json.loads(body)
    status = (up.get("status") or "").lower()
    if status == "completed":
        fid = (up.get("file") or {}).get("id")
        if not fid:
            raise RuntimeError("upload completed without file id")
        return fid
    upload_url = up.get("upload_url")
    upload_id = up.get("id")
    headers = up.get("upload_headers") or {}
    method = (up.get("upload_method") or "PUT").upper()
    if not upload_url or not upload_id:
        raise RuntimeError("pending upload missing id or upload_url")
    _put_bytes(
        upload_url,
        content,
        api_key=api_key if _same_origin(base, upload_url) else "",
        headers=headers,
        method=method,
    )
    c_code, c_body = _post_json(
        base + f"/v1/uploads/{upload_id}/complete",
        {"sha256sum": _sha256(content)},
        api_key=api_key,
        timeout=30,
    )
    if c_code >= 400:
        raise RuntimeError(f"complete upload: {c_body}")
    completed = json.loads(c_body)
    fid = (completed.get("file") or {}).get("id")
    if not fid:
        raise RuntimeError("complete upload returned no file id")
    return fid


def _zip_file_id(job: dict) -> str:
    files = job.get("files") or []
    if not files:
        return ""
    f0 = files[0]
    if (f0.get("status") or "").lower() != "completed":
        return ""
    out = f0.get("output_files") or {}
    z = out.get("zip") or {}
    return z.get("file_id") or z.get("id") or ""


def _download_file_bytes(base: str, file_id: str, api_key: str) -> bytes:
    url = base + f"/v1/files/{file_id}/content"
    req = urllib.request.Request(url, method="GET")
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    with urllib.request.urlopen(req, timeout=APP_ENV.mineru_timeout_sec) as resp:
        return read_stream_capped(resp, MAX_RESULT_PACKAGE_BYTES)


# --- Tasks (4.1+) ---


def _parse_tasks(
    endpoint: str, content: bytes, file_name: str, file_type: str, cfg: dict, api_key: str
) -> Document:
    base = endpoint.rstrip("/")
    upload_name = _upload_file_name(file_name, file_type)
    payload: dict[str, Any] = {
        "files": [
            {
                "file_name": upload_name,
                "bytes": len(content),
                "sha256sum": _sha256(content),
            }
        ],
        "output_formats": ["default"],
    }
    tier = _resolve_tier(cfg.get("mineru_tier"))
    if tier:
        payload["tier"] = tier
    ocr = cfg.get("mineru_parse_method") or "auto"
    if ocr:
        payload["ocr_mode"] = ocr
    code, body = _post_json(base + "/v1/tasks", payload, api_key=api_key, timeout=30)
    if code >= 400:
        raise RuntimeError(f"create parse task: {body}")
    task = json.loads(body)
    task_id = task.get("task_id")
    if not task_id:
        raise RuntimeError("create parse task: response has no task_id")
    files = task.get("files") or []
    if len(files) != 1 or not files[0].get("file_id"):
        raise RuntimeError(f"parse task {task_id}: expected one file with a file_id")
    file_id = files[0]["file_id"]
    uploaded = False
    queried = False
    deadline = time.time() + APP_ENV.mineru_timeout_sec
    sleep = 2.0
    try:
        while time.time() < deadline:
            if queried or uploaded:
                code, body = _get(base + f"/v1/tasks/{task_id}", timeout=30, api_key=api_key)
                if code >= 400:
                    raise RuntimeError(f"poll task: {body}")
                task = json.loads(body)
            files = task.get("files") or []
            if len(files) != 1:
                raise RuntimeError(f"parse task {task_id}: inconsistent file identity")
            f0 = files[0]
            status = (task.get("status") or "").lower()
            fstatus = (f0.get("status") or "").lower()
            if task.get("error") or f0.get("error"):
                raise RuntimeError(f"parse task failed: {task.get('error') or f0.get('error')}")
            if fstatus == "completed":
                if not queried:
                    queried = True
                    continue
                result_url = f0.get("result_url") or ""
                if not result_url:
                    raise RuntimeError(f"parse task {task_id} completed without result_url")
                zip_data = _get_bytes_url(result_url, api_key if _same_origin(base, result_url) else "")
                md, images = extract_markdown_zip(zip_data, log_label="MinerU")
                cl = content_list_from_zip(zip_data)
                return _finalize_doc(
                    md,
                    images,
                    content,
                    file_name,
                    file_type,
                    engine="mineru",
                    content_list=cl,
                )
            if fstatus in ("failed", "canceled"):
                raise RuntimeError(f"parse task {task_id} file {file_id} {fstatus}")
            if fstatus == "waiting-file" and not uploaded:
                up = f0.get("upload") or {}
                url = up.get("url") or ""
                if not url:
                    raise RuntimeError(f"parse task {task_id}: upload action has no URL")
                _put_bytes(
                    url,
                    content,
                    api_key=api_key if _same_origin(base, url) else "",
                    headers=up.get("headers") or {},
                )
                uploaded = True
                queried = True
                continue
            if status in ("completed", "partial", "failed", "canceled") and fstatus != "completed":
                raise RuntimeError(f"parse task {task_id} ended {status}")
            time.sleep(sleep)
            sleep = min(sleep * 2, 30)
            queried = True
        raise RuntimeError(f"parse task {task_id} timeout")
    finally:
        try:
            _delete(base + f"/v1/tasks/{task_id}", api_key=api_key)
        except Exception:
            pass


# --- legacy ---


def _parse_legacy(
    endpoint: str, content: bytes, file_name: str, file_type: str, cfg: dict, api_key: str
) -> Document:
    boundary = "----ragbaseMinerU"
    upload_name = _upload_file_name(file_name, file_type)
    fields = {
        "return_md": "true",
        "return_images": "true",
        "table_enable": str(_bool(cfg.get("mineru_enable_table"), True)).lower(),
        "formula_enable": str(_bool(cfg.get("mineru_enable_formula"), True)).lower(),
        "parse_method": cfg.get("mineru_parse_method") or "auto",
        "start_page_id": "0",
        "end_page_id": "99999",
        "backend": cfg.get("mineru_model") or "pipeline",
        "response_format_zip": "false",
        "return_middle_json": "false",
        "return_model_output": "false",
        "return_content_list": "true",
        "lang_list": cfg.get("mineru_language") or "ch",
    }
    parts: list[bytes] = []
    for k, v in fields.items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
        )
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="files"; filename="{upload_name}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n"
        ).encode()
        + content
        + f"\r\n--{boundary}--\r\n".encode()
    )
    body = b"".join(parts)
    req = urllib.request.Request(
        endpoint.rstrip("/") + "/file_parse",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    with urllib.request.urlopen(req, timeout=APP_ENV.mineru_timeout_sec) as resp:
        raw = resp.read()
    data = json.loads(raw.decode("utf-8"))
    results = data.get("results") or {}
    entry = None
    for key in _result_lookup_keys(upload_name):
        if key in results and (
            results[key].get("md_content") or results[key].get("images")
        ):
            entry = results[key]
            break
    if entry is None:
        for v in results.values():
            if v.get("md_content") or v.get("images"):
                entry = v
                break
    if entry is None:
        md = data.get("md_content") or data.get("markdown") or ""
        return Document(content=normalize_mineru_markdown(md), metadata={"engine": "mineru_legacy"})
    md = normalize_mineru_markdown(entry.get("md_content") or "")
    images = _decode_b64_images(md, entry.get("images") or {})
    cl_raw = entry.get("content_list")
    content_list: bytes | None = None
    if isinstance(cl_raw, (bytes, bytearray)):
        content_list = bytes(cl_raw)
    elif cl_raw is not None:
        content_list = json.dumps(cl_raw, ensure_ascii=False).encode("utf-8")
    return _finalize_doc(
        md,
        images,
        content,
        file_name,
        file_type,
        engine="mineru_legacy",
        content_list=content_list,
    )


# --- cloud ---


def _parse_cloud(content: bytes, file_name: str, file_type: str, cfg: dict) -> Document:
    api_key = (
        cfg.get("mineru_cloud_api_key")
        or cfg.get("mineru_api_key")
        or os.environ.get("MINERU_CLOUD_API_KEY", "")
    )
    if not api_key:
        raise RuntimeError("mineru_cloud api key missing")
    endpoint = (
        cfg.get("mineru_cloud_endpoint")
        or os.environ.get("MINERU_CLOUD_ENDPOINT", "https://mineru.net/api/v4")
    ).rstrip("/")
    ext = Path(file_name).suffix
    if not ext and file_type:
        ext = "." + file_type.lstrip(".")
    if not ext:
        ext = ".pdf"
    stem = Path(file_name).stem or "document"
    safe_name = f"{stem}{ext}"
    if ext.lower() == ".pdf":
        return _cloud_split_pdf(content, safe_name, file_type or "pdf", cfg, endpoint, api_key)
    md, images, cl = _cloud_submit_and_poll(endpoint, api_key, content, safe_name, cfg)
    return _finalize_doc(
        md, images, content, file_name, file_type, engine="mineru_cloud", content_list=cl
    )


def _cloud_split_pdf(
    content: bytes, file_name: str, file_type: str, cfg: dict, endpoint: str, api_key: str
) -> Document:
    parts = _split_pdf_for_cloud(content)
    if len(parts) == 1:
        md, images, cl = _cloud_submit_and_poll(endpoint, api_key, parts[0], file_name, cfg)
        return _finalize_doc(
            md, images, content, file_name, file_type, engine="mineru_cloud", content_list=cl
        )
    markdowns: list[str] = []
    all_images: dict[str, str] = {}
    stem = Path(file_name).stem or "doc"
    for i, part in enumerate(parts):
        part_name = f"{stem}_part{i + 1}.pdf"
        md, images, _cl = _cloud_submit_and_poll(endpoint, api_key, part, part_name, cfg)
        for ref, b64 in images.items():
            new_ref = f"part-{i + 1}/{ref}"
            md = md.replace(f"]({ref})", f"]({new_ref})")
            md = md.replace(f'src="{ref}"', f'src="{new_ref}"')
            md = md.replace(f"src='{ref}'", f"src='{new_ref}'")
            all_images[new_ref] = b64
        markdowns.append(f"<!-- Original PDF part {i + 1}/{len(parts)} -->\n\n{md}")
    return Document(
        content="\n\n".join(markdowns),
        images=all_images,
        metadata={"engine": "mineru_cloud", "parts": len(parts)},
    )


def _cloud_submit_and_poll(
    endpoint: str, api_key: str, content: bytes, file_name: str, cfg: dict
) -> tuple[str, dict[str, str], bytes | None]:
    payload = {
        "files": [{"name": file_name, "data_id": str(uuid.uuid4())}],
        "model_version": cfg.get("mineru_cloud_model") or "pipeline",
        "is_ocr": _bool(cfg.get("mineru_cloud_enable_ocr"), True),
        "enable_formula": _bool(cfg.get("mineru_cloud_enable_formula"), True),
        "enable_table": _bool(cfg.get("mineru_cloud_enable_table"), True),
        "language": cfg.get("mineru_cloud_language") or "ch",
    }
    if Path(file_name).suffix.lower() == ".html":
        payload["model_version"] = "MinerU-HTML"
    code, body = _post_json(
        endpoint.rstrip("/") + "/file-urls/batch",
        payload,
        api_key=api_key,
        timeout=30,
    )
    if code >= 400:
        raise RuntimeError(f"mineru cloud batch failed: {body}")
    data = json.loads(body)
    if data.get("code") not in (None, 0):
        raise RuntimeError(f"API error: {data.get('msg')}")
    urls = (data.get("data") or {}).get("file_urls") or data.get("file_urls") or []
    if not urls:
        raise RuntimeError("mineru cloud returned no upload urls")
    _put_bytes(urls[0], content, api_key="")
    batch_id = (data.get("data") or {}).get("batch_id") or data.get("batch_id")
    if not batch_id:
        raise RuntimeError("mineru cloud missing batch_id")
    deadline = time.time() + APP_ENV.mineru_cloud_timeout_sec
    sleep = 3.0
    while time.time() < deadline:
        st_code, st_body = _get(
            endpoint.rstrip("/") + f"/extract-results/batch/{batch_id}",
            timeout=30,
            api_key=api_key,
        )
        if st_code >= 400:
            raise RuntimeError(st_body)
        st = json.loads(st_body)
        if st.get("code") not in (None, 0):
            raise RuntimeError(f"poll error: {st.get('msg')}")
        items = _extract_result_items(st)
        if not items:
            time.sleep(sleep)
            sleep = min(sleep * 1.5, 30)
            continue
        item = items[0]
        state = str(item.get("state") or "").lower()
        if state == "failed":
            raise RuntimeError(f"MinerU Cloud task failed: {item.get('err_msg')}")
        if state == "done":
            return _cloud_done_result(item)
        time.sleep(sleep)
        sleep = min(sleep * 1.5, 30)
    raise RuntimeError("mineru cloud timeout")


def _extract_result_items(st: dict) -> list[dict]:
    raw = (st.get("data") or {}).get("extract_result")
    if raw is None:
        return []
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, dict)]
    if isinstance(raw, dict):
        return [raw]
    return []


def _cloud_done_result(item: dict) -> tuple[str, dict[str, str], bytes | None]:
    text = item.get("markdown") or item.get("content") or item.get("text") or ""
    if text:
        return normalize_mineru_markdown(text), {}, None
    zip_url = item.get("full_zip_url") or ""
    if not zip_url:
        raise RuntimeError("MinerU Cloud state=done but no markdown/content or full_zip_url")
    if not _ssrf_ok(zip_url):
        raise RuntimeError("zip URL blocked by SSRF check")
    zip_data = _get_bytes_url(zip_url, api_key="")
    md, images = extract_markdown_zip(zip_data, log_label="MinerUCloud")
    return normalize_mineru_markdown(md), images, content_list_from_zip(zip_data)


def _split_pdf_for_cloud(content: bytes, max_pages: int = 100, max_bytes: int = 10 * 1024 * 1024) -> list[bytes]:
    """大 PDF 用 qpdf 按页拆分；无 qpdf 则整文件提交。"""
    try:
        from pypdf import PdfReader

        pages = len(PdfReader(io.BytesIO(content)).pages)
    except Exception:
        return [content]
    if pages <= max_pages and len(content) <= max_bytes:
        return [content]
    qpdf = shutil.which("qpdf")
    if not qpdf:
        return [content]
    out: list[bytes] = []
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "in.pdf"
        src.write_bytes(content)
        start = 1
        while start <= pages:
            end = min(start + max_pages - 1, pages)
            raw = _qpdf_range(qpdf, src, start, end, Path(td))
            if raw is None:
                return [content]
            if len(raw) > max_bytes and end > start:
                mid = (start + end) // 2
                left = _qpdf_range(qpdf, src, start, mid, Path(td))
                right = _qpdf_range(qpdf, src, mid + 1, end, Path(td))
                out.extend([left, right] if left and right else [raw])
            else:
                out.append(raw)
            start = end + 1
    return out or [content]


def _qpdf_range(qpdf: str, src, start: int, end: int, td) -> bytes | None:
    dst = Path(td) / f"part_{start}_{end}.pdf"
    try:
        subprocess.run(
            [qpdf, "--deterministic-id", str(src), "--pages", ".", f"{start}-{end}", "--", str(dst)],
            check=False,
            timeout=120,
            capture_output=True,
        )
        if not dst.exists():
            return None
        return dst.read_bytes()
    except Exception:
        return None


# --- finalize / helpers ---


def _finalize_doc(
    md: str,
    images: dict[str, str],
    original: bytes,
    file_name: str,
    file_type: str,
    *,
    engine: str,
    content_list: bytes | None = None,
) -> Document:
    md = normalize_mineru_markdown(md)
    md, images = ensure_original_image_ref(
        file_name=file_name, file_type=file_type, content=original, md=md, images=images
    )
    blocks = mineru_source_blocks(md, content_list, file_type or Path(file_name).suffix)
    image_locs = attach_mineru_image_locators(images, content_list, file_type or Path(file_name).suffix)
    meta: dict[str, Any] = {"engine": engine}
    if image_locs:
        meta["image_source_locators"] = image_locs
    return Document(content=md, images=images, source_blocks=blocks, metadata=meta)


def _decode_b64_images(md: str, images_b64: dict[str, str]) -> dict[str, str]:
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


def _endpoint(cfg: dict | None) -> str:
    cfg = cfg or {}
    return (
        cfg.get("mineru_endpoint")
        or os.environ.get("RAGBASE_MINERU_ENDPOINT")
        or os.environ.get("MINERU_ENDPOINT")
        or ""
    )


def _api_key(cfg: dict | None) -> str:
    cfg = cfg or {}
    return cfg.get("mineru_server_api_key") or os.environ.get("RAGBASE_MINERU_API_KEY", "")


def _resolve_tier(raw) -> str:
    tier = str(raw or "").strip().lower()
    return tier if tier in _V1_TIERS else ""


def _upload_file_name(file_name: str, file_type: str) -> str:
    clean = (file_name or "").replace("\\", "/").split("/")[-1]
    clean = "".join(ch for ch in clean if ch not in "\r\n\0").strip()
    if clean and clean not in (".", "..", "/"):
        if not Path(clean).suffix:
            ft = _clean_file_type(file_type)
            if ft:
                return f"{clean}.{ft}"
        return clean
    ft = _clean_file_type(file_type)
    return f"document.{ft}" if ft else "document"


def _clean_file_type(file_type: str) -> str:
    ft = (file_type or "").lower().strip().lstrip(".")
    return ft if re.fullmatch(r"[a-z0-9]+", ft or "") else ""


def _result_lookup_keys(upload_file_name: str) -> list[str]:
    stem = Path(upload_file_name).stem
    keys = []
    if stem and stem != ".":
        keys.append(stem)
    keys.extend(["document", "files"])
    return keys


def _mime_for_name(name: str) -> str:
    import mimetypes

    mime, _ = mimetypes.guess_type(name)
    return mime or "application/octet-stream"


def _bool(val, default: bool) -> bool:
    if val is None or val == "":
        return default
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() in ("1", "true", "yes", "on")


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _same_origin(a: str, b: str) -> bool:
    pa, pb = urlparse(a), urlparse(b)
    return (pa.scheme, pa.hostname, pa.port) == (pb.scheme, pb.hostname, pb.port)


def _ssrf_ok(url: str) -> bool:
    # 自建 MinerU 常跑在内网；仅当显式开启 SSRF 校验时拦截
    if os.environ.get("RAGBASE_MINERU_SSRF_CHECK", "").lower() in ("1", "true", "yes"):
        safe, _ = is_ssrf_safe_url(url)
        return bool(safe)
    return True


def _get(url: str, *, timeout: float, api_key: str = "") -> tuple[int, str]:
    req = urllib.request.Request(url, method="GET")
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")


def _get_bytes_url(url: str, api_key: str = "") -> bytes:
    req = urllib.request.Request(url, method="GET")
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    with urllib.request.urlopen(req, timeout=APP_ENV.mineru_timeout_sec) as resp:
        return read_stream_capped(resp, MAX_RESULT_PACKAGE_BYTES)


def _post_json(url: str, payload: dict, *, api_key: str = "", timeout: float = 30) -> tuple[int, str]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")


def _delete(url: str, *, api_key: str = "") -> None:
    req = urllib.request.Request(url, method="DELETE")
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
    except urllib.error.HTTPError:
        pass


def _put_bytes(
    url: str,
    content: bytes,
    *,
    api_key: str = "",
    headers: dict | None = None,
    method: str = "PUT",
) -> None:
    req = urllib.request.Request(url, data=content, method=method)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    with urllib.request.urlopen(req, timeout=600) as resp:
        resp.read()
