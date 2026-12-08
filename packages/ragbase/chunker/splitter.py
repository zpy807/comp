"""Legacy 递归分块：包装 docreader TextSplitter（对齐 Go SplitText / TierLegacy）。"""

from __future__ import annotations

from ragbase.chunker.budget import enforce_chunk_budget, token_rune_budget
from ragbase.chunker.types import (
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    ChildChunk,
    Chunk,
    ParentChildResult,
    SplitterConfig,
)
from ragbase.docreader.splitter.splitter import TextSplitter


def DefaultConfig() -> SplitterConfig:
    return SplitterConfig(
        chunk_size=DEFAULT_CHUNK_SIZE,
        chunk_overlap=DEFAULT_CHUNK_OVERLAP,
        separators=["\n\n", "\n", "。"],
    )


def SplitText(text: str, cfg: SplitterConfig) -> list[Chunk]:
    """用现有 TextSplitter 切文本，产出带 start/end/content/seq 的 Chunk。"""
    if not text:
        return []

    chunk_size = cfg.chunk_size if cfg.chunk_size > 0 else DEFAULT_CHUNK_SIZE
    chunk_overlap = cfg.chunk_overlap if cfg.chunk_overlap >= 0 else 0
    separators = cfg.separators or ["\n\n", "\n", "。"]

    budget = token_rune_budget(cfg)
    if budget > 0 and budget < chunk_size:
        chunk_size = budget

    # TextSplitter 要求 overlap <= chunk_size
    if chunk_overlap > chunk_size:
        chunk_overlap = chunk_size // 2

    splitter = TextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=list(separators),
        length_function=len,
    )
    pieces = splitter.split_text(text)
    out: list[Chunk] = []
    for i, (start, end, content) in enumerate(pieces):
        out.append(Chunk(content=content, start=start, end=end, seq=i))
    if budget > 0:
        out = enforce_chunk_budget(out, budget)
    return out


def map_children_to_source(parent: Chunk, children: list[Chunk]) -> list[Chunk]:
    """把子块在父块内的偏移，平移成全文偏移。"""
    offset = parent.end - len(parent.content)
    out: list[Chunk] = []
    for child in children:
        mapped = Chunk(
            content=child.content,
            context_header=child.context_header,
            seq=child.seq,
            start=max(parent.start, offset + child.start),
            end=offset + child.end,
        )
        if mapped.end <= mapped.start:
            continue
        out.append(mapped)
    return out


def SplitTextParentChild(
    text: str, parent_cfg: SplitterConfig, child_cfg: SplitterConfig
) -> ParentChildResult:
    parents = SplitText(text, parent_cfg)
    if not parents:
        return ParentChildResult()

    new_parents: list[Chunk] = []
    children: list[ChildChunk] = []
    child_seq = 0
    budget = token_rune_budget(child_cfg)
    for parent in parents:
        subs = map_children_to_source(parent, SplitText(parent.content, child_cfg))
        if budget > 0:
            subs = enforce_chunk_budget(subs, budget)

        parent_index = -1
        if len(subs) > 1 or (len(subs) == 1 and subs[0].content != parent.content):
            parent_index = len(new_parents)
            new_parents.append(parent)

        for sub in subs:
            children.append(
                ChildChunk(
                    content=sub.content,
                    context_header=sub.context_header,
                    seq=child_seq,
                    start=sub.start,
                    end=sub.end,
                    parent_index=parent_index,
                )
            )
            child_seq += 1
    return ParentChildResult(parents=new_parents, children=children)


mapChildrenToSource = map_children_to_source
