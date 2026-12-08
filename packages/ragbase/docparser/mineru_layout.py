"""MinerU content_list / MiddleJson → source_blocks（对齐 Go mineru_layout.go）。"""

from __future__ import annotations

import html
import json
import math
import re
import zipfile
import io
from typing import Any
from urllib.parse import unquote

from ragbase.sourceloc import Unit, align, merge_locators
from ragbase.sourceloc.types import SOURCE_LOCATOR_PDF

MINERU_BBOX_SCALE = 1000.0
_HTML_TAG_RE = re.compile(r"<[^>]+>")

IMAGE_FORMATS = {"jpg", "jpeg", "png", "gif", "bmp", "tiff", "webp"}


def is_image_format(file_type: str) -> bool:
    return (file_type or "").lower().lstrip(".") in IMAGE_FORMATS


def content_list_from_zip(zip_data: bytes) -> bytes | None:
    """优先 MiddleJson 2.0，再退回 content_list.json。"""
    try:
        zr = zipfile.ZipFile(io.BytesIO(zip_data))
    except zipfile.BadZipFile:
        return None
    try:
        candidates = []
        for name in zr.namelist():
            lower = name.lower()
            if lower.endswith("middle_json.json") or lower.endswith("content_list.json"):
                candidates.append(name)
        if not candidates:
            return None

        def _key(n: str):
            lower = n.lower()
            return (
                0 if lower.endswith("middle_json.json") else 1,
                n.count("/"),
                n,
            )

        candidates.sort(key=_key)
        for name in candidates:
            try:
                info = zr.getinfo(name)
                if info.file_size > (64 << 20):
                    continue
                data = zr.read(name)
            except Exception:
                continue
            if name.lower().endswith("middle_json.json"):
                try:
                    doc = json.loads(data)
                except Exception:
                    continue
                if doc.get("schema") != "docvortex.middle" or doc.get("schema_version") != "2.0":
                    continue
            return data
        return None
    finally:
        zr.close()


def mineru_source_blocks(markdown: str, content_list: bytes | None, file_type: str) -> list[dict]:
    ft = (file_type or "").lower().lstrip(".")
    if ft != "pdf" and not is_image_format(ft):
        return []
    raw = (content_list or b"").strip()
    if not raw:
        return []
    if raw[:1] == b"{":
        return mineru_middle_source_blocks(markdown, raw)
    items = decode_mineru_content_list(raw)
    if not items:
        return []
    units: list[Unit] = []
    for i, it in enumerate(items):
        page_idx = it.get("page_idx")
        if page_idx is None or int(page_idx) < 0:
            continue
        page_idx = int(page_idx)
        loc: dict[str, Any] = {
            "type": SOURCE_LOCATOR_PDF,
            "page": page_idx + 1,
            "source_id": f"mineru:legacy:{page_idx}:{i}",
        }
        bbox, ok = mineru_bbox(it.get("bbox") or [])
        if ok:
            loc["bbox"] = bbox
        units.append(Unit(text=_item_text(it), locator=loc))
    return align(markdown, units)


def decode_mineru_content_list(raw: bytes) -> list[dict]:
    raw = raw.strip()
    if not raw:
        return []
    if raw[:1] == b'"':
        try:
            inner = json.loads(raw)
        except Exception:
            return []
        if not isinstance(inner, str):
            return []
        raw = inner.encode("utf-8")
    try:
        items = json.loads(raw)
    except Exception:
        return []
    return items if isinstance(items, list) else []


def _item_text(it: dict) -> str:
    parts = [it.get("text") or ""]
    parts.extend(_raw_strings(it.get("table_caption")))
    parts.extend(_raw_strings(it.get("image_caption")))
    table_body = it.get("table_body") or ""
    if table_body:
        parts.append(_HTML_TAG_RE.sub(" ", table_body))
    parts.append(it.get("code_body") or "")
    parts.extend(_raw_strings(it.get("list_items")))
    return " ".join(p for p in parts if p).strip()


def _raw_strings(raw) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(x) for x in raw if x is not None]
    if isinstance(raw, str):
        return [raw]
    return []


def mineru_bbox(b: list) -> tuple[list[float] | None, bool]:
    if not isinstance(b, list) or len(b) != 4:
        return None, False
    try:
        vals = [float(x) for x in b]
    except (TypeError, ValueError):
        return None, False
    if vals[2] <= vals[0] or vals[3] <= vals[1]:
        return None, False
    for v in vals:
        if math.isnan(v) or math.isinf(v) or v < 0 or v > MINERU_BBOX_SCALE:
            return None, False
    return [v / MINERU_BBOX_SCALE for v in vals], True


def mineru_middle_source_blocks(markdown: str, raw: bytes) -> list[dict]:
    try:
        doc = json.loads(raw)
    except Exception:
        return []
    if doc.get("schema") != "docvortex.middle" or doc.get("schema_version") != "2.0":
        return []
    units: list[Unit] = []
    previous_page = -1
    for page in doc.get("pages") or []:
        page_idx = page.get("page_idx")
        if page_idx is None or int(page_idx) <= previous_page:
            return []
        previous_page = int(page_idx)
        previous_block = -1
        for block in page.get("blocks") or []:
            index = block.get("index")
            if index is None or int(index) <= previous_block:
                return []
            previous_block = int(index)
            ref = f"mineru:2:{previous_page}:{previous_block}"
            units.extend(_middle_units(block, previous_page + 1, ref, None))
    return align(markdown, units)


def _middle_units(block: dict, page: int, ref: str, parent_box) -> list[Unit]:
    box = block.get("bbox") or parent_box
    loc: dict[str, Any] = {"type": SOURCE_LOCATOR_PDF, "page": page, "source_id": ref}
    if _normalized_box(box):
        loc["bbox"] = list(box)
    typ = block.get("type") or ""
    if typ in ("list", "index", "table", "image", "chart", "code"):
        children = block.get("content")
        if not isinstance(children, list):
            return []
        out: list[Unit] = []
        for i, child in enumerate(children):
            if isinstance(child, dict):
                out.extend(_middle_units(child, page, f"{ref}/{i}", box))
        return out
    text = _middle_text(block.get("content"))
    if typ in ("table_body", "chart_body"):
        text = html.unescape(_HTML_TAG_RE.sub(" ", text))
    if not text.strip():
        return []
    return [Unit(text=text, locator=loc)]


def _middle_text(raw) -> str:
    if isinstance(raw, str):
        return raw
    if isinstance(raw, list):
        parts = []
        for span in raw:
            if isinstance(span, dict):
                parts.append(_middle_text(span.get("content")))
            elif isinstance(span, str):
                parts.append(span)
        return "".join(parts)
    return ""


def _normalized_box(box) -> bool:
    if not isinstance(box, list) or len(box) != 4:
        return False
    try:
        vals = [float(x) for x in box]
    except (TypeError, ValueError):
        return False
    if vals[0] >= vals[2] or vals[1] >= vals[3]:
        return False
    for v in vals:
        if math.isnan(v) or math.isinf(v) or v < 0 or v > 1:
            return False
    return True


def normalize_mineru_image_path(p: str) -> str:
    p = (p or "").strip()
    if not p:
        return ""
    try:
        decoded = unquote(p)
        if decoded:
            p = decoded
    except Exception:
        pass
    for prefix in ("./", "/", "images/"):
        if p.startswith(prefix):
            p = p[len(prefix) :]
    return p


def attach_mineru_image_locators(images: dict[str, str], raw: bytes | None, file_type: str) -> dict[str, list[dict]]:
    """按图片路径挂 locator；返回 original_ref → locators。"""
    ft = (file_type or "").lower().lstrip(".")
    if not images or (ft != "pdf" and not is_image_format(ft)):
        return {}
    by_path: dict[str, list[dict]] = {}

    def add(path: str, loc: dict) -> None:
        key = normalize_mineru_image_path(path)
        if not key:
            return
        loc = dict(loc)
        loc["mapping"] = "exact"
        by_path[key] = merge_locators(by_path.get(key) or [], [loc])

    raw = (raw or b"").strip()
    if raw[:1] == b"{":
        try:
            doc = json.loads(raw)
        except Exception:
            return {}
        if doc.get("schema") != "docvortex.middle" or doc.get("schema_version") != "2.0":
            return {}

        def visit(block: dict, page: int, ref: str, parent_box) -> None:
            box = block.get("bbox") or parent_box
            loc: dict[str, Any] = {"type": SOURCE_LOCATOR_PDF, "page": page, "source_id": ref}
            if _normalized_box(box):
                loc["bbox"] = list(box)
            add(block.get("image_path") or "", loc)
            typ = block.get("type") or ""
            if typ in ("list", "index", "table", "image", "chart", "code"):
                children = block.get("content")
                if isinstance(children, list):
                    for i, child in enumerate(children):
                        if isinstance(child, dict):
                            visit(child, page, f"{ref}/{i}", box)

        previous_page = -1
        for page in doc.get("pages") or []:
            page_idx = page.get("page_idx")
            if page_idx is None or int(page_idx) <= previous_page:
                return {}
            previous_page = int(page_idx)
            previous_block = -1
            for block in page.get("blocks") or []:
                index = block.get("index")
                if index is None or int(index) <= previous_block:
                    return {}
                previous_block = int(index)
                visit(block, previous_page + 1, f"mineru:2:{previous_page}:{previous_block}", None)
    else:
        for i, item in enumerate(decode_mineru_content_list(raw)):
            page_idx = item.get("page_idx")
            if page_idx is None or int(page_idx) < 0:
                continue
            page_idx = int(page_idx)
            loc = {
                "type": SOURCE_LOCATOR_PDF,
                "page": page_idx + 1,
                "source_id": f"mineru:legacy:{page_idx}:{i}",
            }
            bbox, ok = mineru_bbox(item.get("bbox") or [])
            if ok:
                loc["bbox"] = bbox
            add(item.get("img_path") or "", loc)

    out: dict[str, list[dict]] = {}
    for ref in images:
        key = normalize_mineru_image_path(ref)
        if key in by_path:
            out[ref] = by_path[key]
    return out
