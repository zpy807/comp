"""Wire form of source blocks（进程内不依赖 gRPC proto）。"""

from __future__ import annotations

import json
from typing import Any


def source_blocks_to_dicts(document) -> list[dict[str, Any]]:
    """把 Document.source_blocks 规范成可入库/可序列化的列表。"""
    out: list[dict[str, Any]] = []
    for block in getattr(document, "source_blocks", None) or []:
        try:
            start, end = int(block["start"]), int(block["end"])
            locator = block["locator"]
            if end <= start or start < 0 or not locator.get("type"):
                continue
            out.append(
                {
                    "start": start,
                    "end": end,
                    "locator": locator,
                    "locator_json": json.dumps(locator, ensure_ascii=False),
                }
            )
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return out


# 兼容旧名：进程内无 proto，返回 dict 列表
def source_blocks_to_proto(document) -> list:
    return source_blocks_to_dicts(document)
