"""统一引擎列表（builtin/markitdown/odl + mineru/paddle/anydoc/simple）。对齐 Go engines.go。"""

from __future__ import annotations

import os
from typing import Any

from ragbase.docreader.parser.registry import registry as local_registry
from ragbase.docparser import anydoc_adapter, mineru, paddleocr_vl, ragbasecloud


def list_all_engines(parser_engine_config: dict[str, Any] | None = None) -> list[dict]:
    cfg = parser_engine_config or {}
    rows = list(local_registry.list_engines())
    names = {r["name"] for r in rows}

    extras = [
        {
            "name": "simple",
            "description": "Simple format & image parsing (no external service required)",
            "file_types": sorted(
                [
                    "md",
                    "markdown",
                    "txt",
                    "csv",
                    "json",
                    "jpg",
                    "jpeg",
                    "png",
                    "gif",
                    "bmp",
                    "tiff",
                    "webp",
                    "mp3",
                    "wav",
                    "m4a",
                    "flac",
                    "ogg",
                ]
            ),
            "available": True,
            "unavailable_reason": "",
        },
        {
            "name": "anydoc",
            "description": "anydoc in-process office document converter (no external service required)",
            "file_types": sorted(anydoc_adapter.SUPPORTED),
            **_avail(*anydoc_adapter.anydoc_available()),
        },
        {
            "name": "mineru",
            "description": "MinerU self-hosted service",
            # 对齐 Go：xlsx 列入；xls 故意不列
            "file_types": [
                "pdf",
                "jpg",
                "jpeg",
                "png",
                "bmp",
                "tiff",
                "doc",
                "docx",
                "ppt",
                "pptx",
                "xlsx",
            ],
            **_avail(*mineru.mineru_available(cfg)),
        },
        {
            "name": "mineru_cloud",
            "description": "MinerU Cloud API",
            "file_types": [
                "pdf",
                "jpg",
                "jpeg",
                "png",
                "bmp",
                "tiff",
                "doc",
                "docx",
                "ppt",
                "pptx",
            ],
            **_avail(
                bool(
                    cfg.get("mineru_cloud_api_key")
                    or cfg.get("mineru_api_key")
                    or os.environ.get("MINERU_CLOUD_API_KEY")
                ),
                ""
                if (
                    cfg.get("mineru_cloud_api_key")
                    or cfg.get("mineru_api_key")
                    or os.environ.get("MINERU_CLOUD_API_KEY")
                )
                else "未配置 MinerU Cloud API Key",
            ),
        },
        {
            "name": "paddleocr_vl",
            "description": "PaddleOCR-VL self-hosted service",
            "file_types": ["pdf", "jpg", "jpeg", "png", "bmp", "tiff"],
            **_avail(*paddleocr_vl.paddle_available(cfg, cloud=False)),
        },
        {
            "name": "paddleocr_vl_cloud",
            "description": "PaddleOCR-VL Cloud API",
            "file_types": ["pdf", "jpg", "jpeg", "png", "bmp", "tiff"],
            **_avail(*paddleocr_vl.paddle_available(cfg, cloud=True)),
        },
        {
            "name": "ragbasecloud",
            "description": "RagbaseCloud document reader",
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
            **_avail(*ragbasecloud.ragbasecloud_available(cfg)),
        },
    ]
    for e in extras:
        if e["name"] not in names:
            rows.append(e)
    return rows


def _avail(ok: bool, reason: str) -> dict:
    return {"available": bool(ok), "unavailable_reason": "" if ok else (reason or "不可用")}
