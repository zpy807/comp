"""对照 modelcontext/leaks.go：编码后仍残留的原始 UUID 报告。"""

from __future__ import annotations

import re
from typing import Any

_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)


def SummarizeLeaks(leaks: list[dict[str, Any]] | list[str]) -> str:
    if not leaks:
        return ""
    parts: list[str] = []
    for item in leaks[:20]:
        if isinstance(item, dict):
            role = str(item.get("role") or item.get("field") or "")
            sample = str(item.get("sample") or item.get("value") or "")
            parts.append(f"{role}:{sample[:48]}" if role else sample[:64])
        else:
            parts.append(str(item)[:64])
    return "; ".join(parts)


def find_uuid_leaks(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for msg in messages or []:
        role = str((msg or {}).get("role") or "")
        content = str((msg or {}).get("content") or "")
        for m in _UUID_RE.finditer(content):
            out.append({"role": role, "sample": m.group(0)})
    return out
