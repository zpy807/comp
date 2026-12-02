"""对照 reranking/image.go：图文向量命中在文本重排被拒后的保留逻辑。"""

from __future__ import annotations

import json
from typing import Any

PICTORIAL_OCR_RUNES = 200
MAX_KEPT_IMAGES = 2
MIN_IMAGE_KEEP_SCORE = 0.25

METADATA_KEPT_BY = "kept_by"
KEPT_BY_IMAGE_VECTOR = "image_vector"

CHUNK_TYPE_IMAGE_VECTOR = "image_vector"


def image_keep_score_for(vector_threshold: float) -> float:
    """对照 ImageKeepScoreFor。"""
    return max(float(vector_threshold), MIN_IMAGE_KEEP_SCORE)


def _is_image_vector_hit(hit: dict[str, Any] | None) -> bool:
    if not hit:
        return False
    ctype = str(hit.get("chunk_type") or "").lower()
    return ctype == CHUNK_TYPE_IMAGE_VECTOR


def _vector_score(hit: dict[str, Any]) -> float:
    try:
        if hit.get("vector_score") is not None:
            return float(hit["vector_score"])
    except (TypeError, ValueError):
        pass
    try:
        return float(hit.get("score") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _ocr_runes(hit: dict[str, Any]) -> int:
    raw = hit.get("image_info")
    if not raw:
        return 0
    try:
        if isinstance(raw, str):
            infos = json.loads(raw)
        elif isinstance(raw, list):
            infos = raw
        else:
            return 0
    except (json.JSONDecodeError, TypeError):
        return 0
    total = 0
    for info in infos or []:
        if not isinstance(info, dict):
            continue
        text = str(info.get("ocr_text") or info.get("OCRText") or "")
        total += len(text)
    return total


def is_pictorial(hit: dict[str, Any]) -> bool:
    """对照 isPictorial：OCR 文字很少则按「以图为主」处理。"""
    infos = hit.get("image_info")
    if not infos:
        return True
    return _ocr_runes(hit) < PICTORIAL_OCR_RUNES


def kept_images(
    candidates: list[dict[str, Any]],
    scores: list[dict[str, Any]],
    passing: list[dict[str, Any]],
    *,
    image_keep_score: float,
    scored_as_image: set[int] | None = None,
) -> list[dict[str, Any]]:
    """对照 keptImages：向量够强的图在文本重排不过阈时仍可保留。"""
    if image_keep_score <= 0:
        return []
    scored_as_image = scored_as_image or set()
    passed: set[int] = {int(s.get("index", -1)) for s in passing}
    kept: list[dict[str, Any]] = []
    for s in scores:
        idx = int(s.get("index", -1))
        if idx < 0 or idx >= len(candidates):
            continue
        hit = candidates[idx]
        if idx in passed or idx in scored_as_image:
            continue
        if not _is_image_vector_hit(hit):
            continue
        if _vector_score(hit) < image_keep_score:
            continue
        if not is_pictorial(hit):
            continue
        kept.append(s)
    kept.sort(
        key=lambda s: _vector_score(candidates[int(s["index"])]),
        reverse=True,
    )
    if len(kept) > MAX_KEPT_IMAGES:
        kept = kept[:MAX_KEPT_IMAGES]
    return kept