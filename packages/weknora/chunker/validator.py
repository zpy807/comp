"""校验某一层分块结果是否够用；不行就让策略链往下走（对齐 Go validator.go）。"""

from __future__ import annotations

import math

from weknora.chunker.types import Chunk, ValidationResult


def ValidateChunks(chunks: list[Chunk], total_chars: int, chunk_size: int) -> ValidationResult:
    if not chunks:
        return ValidationResult(ok=False, reason="no chunks produced")

    if len(chunks) == 1 and total_chars > 2 * chunk_size:
        return ValidationResult(ok=False, reason="single chunk for large document")

    max_len = 0
    min_len = math.inf
    for c in chunks:
        l = len(c.content)
        if l > max_len:
            max_len = l
        if l < min_len:
            min_len = l

    tiny_count = 0
    for i, c in enumerate(chunks):
        if i == len(chunks) - 1:
            continue
        if len(c.content) < 50:
            tiny_count += 1
    if tiny_count > len(chunks) / 4 and tiny_count > 2:
        return ValidationResult(ok=False, reason="too many tiny chunks")

    if max_len < chunk_size / 4 and total_chars > chunk_size:
        return ValidationResult(ok=False, reason="all chunks far below target size")

    if max_len > 2 * chunk_size and chunk_size > 0:
        return ValidationResult(ok=False, reason="chunk exceeds 2x target size")

    return ValidationResult(ok=True)
