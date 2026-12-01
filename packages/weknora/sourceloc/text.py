"""纯文本原文切段（对齐 Go sourceloc/text.go）。"""

from __future__ import annotations

from weknora.sourceloc.types import SOURCE_LOCATOR_TEXT, block_dict


def text_blocks(content: str) -> list[dict]:
    """把未改写的 Markdown/TXT 按段落切成 text locator 块。"""
    blocks: list[dict] = []
    start = -1
    pos = 0
    blank_run = 0
    line_has_text = False
    line_start = 0

    def emit(end: int) -> None:
        nonlocal start
        if start >= 0 and end > start:
            loc = {
                "type": SOURCE_LOCATOR_TEXT,
                "mapping": "exact",
                "start": start,
                "end": end,
            }
            blocks.append(block_dict(start, end, loc))
        start = -1

    for r in content:
        if r == "\n":
            if not line_has_text:
                blank_run += 1
                if blank_run == 1:
                    emit(line_start)
            else:
                blank_run = 0
            line_has_text = False
            line_start = pos + 1
        elif r in " \t\r":
            pass
        else:
            if not line_has_text and start < 0:
                start = line_start
            line_has_text = True
        pos += 1
    emit(pos)
    return blocks
