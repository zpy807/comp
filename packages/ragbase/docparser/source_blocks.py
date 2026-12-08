"""传输形态的 source_blocks 编解码（对齐 Go docparser/source_blocks.go）。"""

from __future__ import annotations

import json
from typing import Any


def decode_source_block(raw: dict[str, Any]) -> dict[str, Any] | None:
    """一条 wire block → 进程内 dict；区间空或 locator 无效则丢弃。"""
    try:
        start = int(raw.get("start") or 0)
        end = int(raw.get("end") or 0)
    except (TypeError, ValueError):
        return None
    locator_json = raw.get("locator_json") or ""
    locator = raw.get("locator")
    if end <= start:
        return None
    if locator is None and locator_json:
        try:
            locator = json.loads(locator_json)
        except (TypeError, ValueError, json.JSONDecodeError):
            return None
    if not isinstance(locator, dict) or not locator.get("type"):
        return None
    return {"start": start, "end": end, "locator": locator}


def source_blocks_from_wire(wire: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    if not wire:
        return []
    out: list[dict[str, Any]] = []
    for w in wire:
        if not isinstance(w, dict):
            continue
        b = decode_source_block(w)
        if b:
            out.append(b)
    return out


def source_blocks_to_wire(blocks: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """进程内 blocks → 带 locator_json 的传输形态。"""
    out: list[dict[str, Any]] = []
    for b in blocks or []:
        try:
            start, end = int(b["start"]), int(b["end"])
            locator = b.get("locator") or {}
            if end <= start or not locator.get("type"):
                continue
            out.append(
                {
                    "start": start,
                    "end": end,
                    "locator": locator,
                    "locator_json": json.dumps(locator, ensure_ascii=False),
                }
            )
        except (KeyError, TypeError, ValueError):
            continue
    return out
