"""对照 searchutil/image_evidence.go：图像证据与 ContextImages。"""

from __future__ import annotations

import json
from typing import Any, Callable

from ragbase.models.imageprep import VISION_IMAGE_LIMITS, Prepare

MAX_CONTEXT_IMAGES = 3


def is_image_evidence(hit: dict[str, Any] | None) -> bool:
    if not hit:
        return False
    matched = hit.get("matched_images") or []
    if matched:
        return True
    ctype = str(hit.get("chunk_type") or "")
    if ctype == "image_vector":
        return True
    meta = hit.get("metadata") or {}
    if isinstance(meta, dict):
        if str(meta.get("image_vector_match") or "") == "true":
            return True
        if str(meta.get("kept_by") or "") == "image_vector":
            return True
    return False


def capture_image_evidence(hit: dict[str, Any]) -> None:
    """对照 CaptureImageEvidence：从 image_info 冻结首图地址。"""
    if not hit:
        return
    if hit.get("matched_images"):
        return
    if str(hit.get("chunk_type") or "") != "image_vector":
        return
    if str(hit.get("match_type") or "") == "history":
        return
    try:
        infos = json.loads(hit.get("image_info") or "[]")
    except Exception:
        return
    if not isinstance(infos, list) or not infos:
        return
    first = infos[0] if isinstance(infos[0], dict) else {}
    url = str(first.get("url") or first.get("original_url") or "").strip()
    if not url:
        return
    hit["matched_images"] = [
        {
            "chunk_id": str(hit.get("id") or ""),
            "knowledge_base_id": str(hit.get("knowledge_base_id") or ""),
            "url": url,
        }
    ]


def context_images(
    results: list[dict[str, Any]] | None,
    read: Callable[[dict[str, Any]], bytes] | None,
    max_images: int = MAX_CONTEXT_IMAGES,
) -> tuple[list[str], list[int]]:
    """
    对照 ContextImages：最多 max_images 张图，按结果顺序，做成 data URI。
    positions 是图片所属结果在 results 中的下标。
    """
    if read is None or max_images <= 0:
        return [], []
    images: list[str] = []
    positions: list[int] = []
    seen: set[tuple[str, str]] = set()
    for i, hit in enumerate(results or []):
        if not is_image_evidence(hit):
            continue
        capture_image_evidence(hit)
        for ref in hit.get("matched_images") or []:
            if len(images) >= max_images:
                return images, positions
            if not isinstance(ref, dict):
                continue
            url = str(ref.get("url") or "").strip()
            kb = str(ref.get("knowledge_base_id") or "")
            if not url or (kb, url) in seen:
                continue
            seen.add((kb, url))
            source = dict(hit)
            source["id"] = str(ref.get("chunk_id") or hit.get("id") or "")
            source["knowledge_base_id"] = kb or str(hit.get("knowledge_base_id") or "")
            source["image_info"] = json.dumps(
                [{"url": url}], ensure_ascii=False
            )
            try:
                data = read(source)
                prepared = Prepare(data, VISION_IMAGE_LIMITS)
            except Exception:
                continue
            images.append(prepared.DataURI())
            positions.append(i)
    return images, positions
