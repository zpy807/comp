"""对照 searchutil/imageinfo.go + imageinfo_match.go 主路径。"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

_MD_IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
_HTML_IMG_SRC = re.compile(
    r"(?i)<img\b([^>]*?)\ssrc\s*=\s*['\"]([^'\"]+)['\"]([^>]*)>"
)
_BLANK_LINES = re.compile(r"\n{3,}")

IMAGE_CHILD_TYPES = frozenset({"image_ocr", "image_caption", "image_vector"})


def is_image_child_chunk_type(chunk_type: str) -> bool:
    return str(chunk_type or "") in IMAGE_CHILD_TYPES


def _parse_infos(image_info_json: str) -> list[dict[str, Any]]:
    if not image_info_json:
        return []
    try:
        data = json.loads(image_info_json)
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    return [x for x in data if isinstance(x, dict)]


def _marshal_infos(infos: list[dict[str, Any]]) -> str:
    if not infos:
        return ""
    return json.dumps(infos, ensure_ascii=False)


def image_urls_in_content(content: str) -> set[str]:
    urls: set[str] = set()
    for m in _MD_IMAGE.finditer(content or ""):
        if m.group(2):
            urls.add(m.group(2))
    for m in _HTML_IMG_SRC.finditer(content or ""):
        src = (m.group(2) or "").strip()
        if src:
            urls.add(src)
    return urls


def filter_image_info_by_content_urls(content: str, image_info_json: str) -> str:
    infos = _parse_infos(image_info_json)
    if not infos:
        return ""
    urls = image_urls_in_content(content)
    if not urls:
        return ""
    filtered = [
        info
        for info in infos
        if info.get("url") in urls or info.get("original_url") in urls
    ]
    return _marshal_infos(filtered)


def prune_markdown_images_by_image_info(content: str, image_info_json: str) -> str:
    allowed: set[str] = set()
    for info in _parse_infos(image_info_json):
        if info.get("url"):
            allowed.add(str(info["url"]))
        if info.get("original_url"):
            allowed.add(str(info["original_url"]))

    def repl(m: re.Match[str]) -> str:
        url = m.group(2) or ""
        return m.group(0) if url in allowed else ""

    filtered = _MD_IMAGE.sub(repl, content or "")
    return _BLANK_LINES.sub("\n\n", filtered).strip("\n")


def clear_image_info_text_matching_body(
    image_info_json: str, recognized: str, chunk_type: str
) -> str:
    if not image_info_json or not recognized:
        return image_info_json
    infos = _parse_infos(image_info_json)
    if not infos:
        return image_info_json
    changed = False
    ctype = str(chunk_type or "")
    for info in infos:
        if ctype == "image_ocr" and info.get("ocr_text") == recognized:
            info["ocr_text"] = ""
            changed = True
        elif ctype == "image_caption" and info.get("caption") == recognized:
            info["caption"] = ""
            changed = True
        elif ctype == "image_vector":
            if info.get("caption") == recognized:
                info["caption"] = ""
                changed = True
            elif info.get("ocr_text") == recognized:
                info["ocr_text"] = ""
                changed = True
    return _marshal_infos(infos) if changed else image_info_json


def _build_image_info_markdown_metadata(img: dict[str, Any]) -> str:
    lines: list[str] = []
    caption = str(img.get("caption") or "").strip()
    ocr = str(img.get("ocr_text") or "").strip()
    if caption:
        lines.append(f"**Image caption:** {caption}")
    if ocr:
        lines.append(f"**Image text (OCR):** {ocr}")
    if not lines:
        return ""
    body = "\n\n".join(lines)
    return "> " + body.replace("\n", "\n> ")


def enrich_content_with_image_info_for_chat(content: str, image_info_json: str) -> str:
    """对照 EnrichContentWithImageInfoForChat。"""
    infos = _parse_infos(image_info_json)
    if not infos:
        return content
    info_map: dict[str, dict[str, Any]] = {}
    for info in infos:
        if info.get("url"):
            info_map[str(info["url"])] = info
        if info.get("original_url"):
            info_map[str(info["original_url"])] = info

    injections: list[tuple[int, str]] = []

    def collect(matches: list[re.Match[str]], *, trim: bool) -> None:
        for m in matches:
            key = m.group(2) or ""
            if trim:
                key = key.strip()
            img = info_map.get(key)
            if not img:
                continue
            meta = _build_image_info_markdown_metadata(img)
            if not meta:
                continue
            injections.append((m.end(), "\n\n" + meta))

    collect(list(_MD_IMAGE.finditer(content or "")), trim=False)
    collect(list(_HTML_IMG_SRC.finditer(content or "")), trim=True)
    injections.sort(key=lambda x: x[0], reverse=True)
    out = content or ""
    for at, text in injections:
        out = out[:at] + text + out[at:]
    return out


def _child_image_info_json(child: Any) -> str:
    """从子块读 image_info；本仓常把 OCR/caption 放 content、URL 放 metadata。"""
    meta = getattr(child, "metadata", None) or {}
    if isinstance(meta, dict) and meta.get("image_info"):
        return str(meta.get("image_info") or "")
    raw = getattr(child, "image_info", None) or ""
    if raw:
        return str(raw)
    ctype = str(getattr(child, "chunk_type", "") or "")
    content = str(getattr(child, "content", "") or "")
    url = ""
    if isinstance(meta, dict):
        url = str(meta.get("url") or meta.get("image_url") or meta.get("original_url") or "")
    if ctype not in ("image_ocr", "image_caption") or (not content and not url):
        return ""
    info: dict[str, Any] = {"url": url, "original_url": url}
    if ctype == "image_ocr":
        info["ocr_text"] = content
    else:
        info["caption"] = content
    return _marshal_infos([info])


def collect_image_info_by_chunk_ids_only(
    session: Any,
    chunk_ids: list[str],
) -> dict[str, str]:
    """对照 CollectImageInfoByChunkIDsOnly：按父块聚合子图 image_info。"""
    ids = [str(x) for x in chunk_ids if x]
    if not ids or session is None:
        return {}
    from ragbase.services.chunk import ChunkService

    children = ChunkService(session).ListChunksByParentIDsOnly(ids)
    if not children:
        return {}

    agg: dict[str, dict[str, dict[str, Any]]] = {}

    def add_info(target_id: str, child: Any) -> None:
        infos = _parse_infos(_child_image_info_json(child))
        if not infos:
            return
        by_url = agg.setdefault(target_id, {})
        for info in infos:
            key = str(info.get("url") or info.get("original_url") or "")
            if not key:
                # 无 URL 时用 chunk id 占位，避免 OCR/caption 丢失
                key = f"chunk:{getattr(child, 'id', '')}"
            if key not in by_url:
                by_url[key] = dict(info)
            else:
                existing = by_url[key]
                if info.get("ocr_text"):
                    existing["ocr_text"] = info["ocr_text"]
                if info.get("caption"):
                    existing["caption"] = info["caption"]

    text_child_ids: list[str] = []
    text_to_parent: dict[str, str] = {}
    for child in children:
        if not getattr(child, "is_enabled", True):
            continue
        ctype = str(getattr(child, "chunk_type", "") or "")
        pid = str(getattr(child, "parent_chunk_id", "") or "")
        if ctype in ("image_ocr", "image_caption"):
            add_info(pid, child)
        elif ctype == "text":
            text_child_ids.append(child.id)
            text_to_parent[child.id] = pid

    if text_child_ids:
        grandchildren = ChunkService(session).ListChunksByParentIDsOnly(text_child_ids)
        for gc in grandchildren:
            if not getattr(gc, "is_enabled", True):
                continue
            ctype = str(getattr(gc, "chunk_type", "") or "")
            if ctype not in ("image_ocr", "image_caption"):
                continue
            text_id = str(getattr(gc, "parent_chunk_id", "") or "")
            # 官方：挂到 text 的父（parent_text id）
            parent_text_id = text_to_parent.get(text_id, "")
            if parent_text_id:
                add_info(parent_text_id, gc)

    out: dict[str, str] = {}
    for cid, by_url in agg.items():
        if by_url:
            out[cid] = _marshal_infos(list(by_url.values()))
    return out