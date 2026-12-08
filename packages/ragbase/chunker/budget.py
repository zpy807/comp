"""按 token 上限硬切块（对齐 Go budget.go）。"""

from __future__ import annotations

from ragbase.chunker.tokens import CharsForTokenLimit
from ragbase.chunker.types import Chunk, LangMixed, SplitterConfig


def TokenBudgetLanguage(cfg: SplitterConfig) -> str:
    if cfg.languages:
        return cfg.languages[0]
    return LangMixed


def token_rune_budget(cfg: SplitterConfig) -> int:
    if cfg.token_limit <= 0:
        return 0
    return CharsForTokenLimit(cfg.token_limit, TokenBudgetLanguage(cfg))


def _rune_split_end(runes: list[str], offset: int, limit: int) -> int:
    end = offset + limit
    if end >= len(runes):
        return len(runes)
    i = end - 1
    while i > offset and i > end - 200:
        if runes[i] in ("\n", " "):
            return i + 1
        i -= 1
    return end


def enforce_chunk_budget(chunks: list[Chunk], budget: int) -> list[Chunk]:
    if budget <= 0 or not chunks:
        return chunks
    out: list[Chunk] = []
    for c in chunks:
        content = list(c.content)
        header_len = len(c.context_header)
        overhead = header_len + (2 if header_len > 0 else 0)
        span_len = c.end - c.start
        prefix_len = len(content) - span_len
        if span_len <= 0:
            prefix_len = len(content)
        elif prefix_len < 0:
            prefix_len = 0

        if overhead + len(content) <= budget:
            c.seq = len(out)
            out.append(c)
            continue

        keep_prefix = prefix_len > 0
        if overhead + prefix_len >= budget:
            c.context_header = ""
            overhead = 0
        if overhead + prefix_len >= budget:
            keep_prefix = False
        body_budget = budget - overhead
        if keep_prefix:
            body_budget -= prefix_len
        if body_budget <= 0:
            c.context_header = ""
            body_budget = budget
            if keep_prefix:
                body_budget -= prefix_len
                if body_budget <= 0:
                    keep_prefix = False
                    body_budget = budget

        body = content[prefix_len:]
        prefix = "".join(content[:prefix_len]) if keep_prefix else ""
        offset = 0
        while offset < len(body):
            end = _rune_split_end(body, offset, body_budget)
            piece = "".join(body[offset:end])
            if offset == 0 and prefix:
                piece = prefix + piece
            out.append(
                Chunk(
                    content=piece,
                    context_header=c.context_header,
                    seq=len(out),
                    start=c.start + offset,
                    end=c.start + end,
                )
            )
            offset = end
    return out


# 对外导出名对齐 Go
enforceChunkBudget = enforce_chunk_budget
tokenRuneBudget = token_rune_budget
