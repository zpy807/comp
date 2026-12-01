"""对齐 Go chunker 默认值与表格表头跟踪。"""

from __future__ import annotations

import re

DEFAULT_CHUNK_SIZE = 512
DEFAULT_CHUNK_OVERLAP = 80

_TABLE_SEP = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$")


def split_text_protected(
    text: str,
    size: int = DEFAULT_CHUNK_SIZE,
    overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[tuple[int, int, str]]:
    text = (text or "").replace("\r\n", "\n")
    if not text.strip():
        return []
    # 优先按段落/换行切
    parts = _recursive_split(text, size)
    merged = _merge_with_overlap(parts, size, overlap)
    return _prepend_table_headers(text, merged)


def _recursive_split(text: str, size: int) -> list[tuple[int, int, str]]:
    if len(text) <= size:
        return [(0, len(text), text)] if text else []
    seps = ["\n\n", "\n", "。", " ", ""]
    for sep in seps:
        if sep == "":
            out = []
            i = 0
            while i < len(text):
                j = min(i + size, len(text))
                out.append((i, j, text[i:j]))
                i = j
            return out
        if sep not in text:
            continue
        pieces: list[tuple[int, int, str]] = []
        start = 0
        while True:
            idx = text.find(sep, start)
            if idx < 0:
                chunk = text[start:]
                if chunk:
                    if len(chunk) > size:
                        pieces.extend(
                            (start + a, start + b, c)
                            for a, b, c in _recursive_split(chunk, size)
                        )
                    else:
                        pieces.append((start, len(text), chunk))
                break
            end = idx + len(sep)
            chunk = text[start:end]
            if len(chunk) > size:
                pieces.extend(
                    (start + a, start + b, c) for a, b, c in _recursive_split(chunk, size)
                )
            elif chunk:
                pieces.append((start, end, chunk))
            start = end
        if pieces:
            return pieces
    return [(0, len(text), text)]


def _merge_with_overlap(
    parts: list[tuple[int, int, str]], size: int, overlap: int
) -> list[tuple[int, int, str]]:
    if not parts:
        return []
    out: list[tuple[int, int, str]] = []
    buf_start, buf_end, buf = parts[0]
    for start, end, content in parts[1:]:
        if len(buf) + len(content) <= size:
            buf += content
            buf_end = end
        else:
            out.append((buf_start, buf_end, buf))
            # overlap：从末尾回退
            if overlap > 0 and len(buf) > overlap:
                ov = buf[-overlap:]
                buf_start = buf_end - len(ov)
                buf = ov + content
            else:
                buf_start = start
                buf = content
            buf_end = end
    out.append((buf_start, buf_end, buf))
    return out


def _prepend_table_headers(
    full: str, chunks: list[tuple[int, int, str]]
) -> list[tuple[int, int, str]]:
    lines = full.splitlines(keepends=True)
    # 找到表头块：header + separator
    headers: list[tuple[int, int, str]] = []  # start,end,header_text
    offset = 0
    i = 0
    while i < len(lines) - 1:
        line = lines[i]
        nxt = lines[i + 1]
        if "|" in line and _TABLE_SEP.match(nxt.strip()):
            start = offset
            header = line + nxt
            end = start + len(header)
            headers.append((start, end, header))
            offset += len(line) + len(nxt)
            i += 2
            continue
        offset += len(line)
        i += 1
    if not headers:
        return chunks
    result = []
    for start, end, content in chunks:
        # 若 chunk 落在某表体内且不以表头开头，则前置表头
        for hs, he, header in headers:
            if start >= he and start < he + 5000 and not content.lstrip().startswith("|"):
                # 粗判断：附近有表格行
                if "|" in content[:200]:
                    content = header + content
                    break
        result.append((start, end, content))
    return result
