"""公开入口：策略链、校验、回退（对齐 Go strategy.go）。"""

from __future__ import annotations

from typing import Optional

from weknora.chunker.budget import enforce_chunk_budget, token_rune_budget
from weknora.chunker.heading_splitter import split_by_headings_impl
from weknora.chunker.heuristic_splitter import split_by_heuristics_impl
from weknora.chunker.profiler import DocProfile, ProfileDocument, SelectStrategy
from weknora.chunker.splitter import SplitText, map_children_to_source
from weknora.chunker.tokens import CharsForTokenLimit
from weknora.chunker.types import (
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    ChildChunk,
    Chunk,
    Diagnostics,
    ParentChildResult,
    SplitterConfig,
    StrategyAuto,
    StrategyHeading,
    StrategyHeuristic,
    StrategyLegacy,
    StrategyRecursive,
    TierHeading,
    TierHeuristic,
    TierLegacy,
    TierRejection,
)
from weknora.chunker.validator import ValidateChunks
from weknora.chunker.budget import TokenBudgetLanguage


def default_chunk_size_and_overlap(cfg: SplitterConfig) -> SplitterConfig:
    size_unset = cfg.chunk_size <= 0
    if size_unset:
        cfg.chunk_size = DEFAULT_CHUNK_SIZE
    if cfg.chunk_overlap < 0 or (cfg.chunk_overlap == 0 and size_unset):
        cfg.chunk_overlap = DEFAULT_CHUNK_OVERLAP
    return cfg


def NormalizeSplitterConfig(cfg: SplitterConfig) -> SplitterConfig:
    cfg = default_chunk_size_and_overlap(cfg)
    if not cfg.separators:
        cfg.separators = ["\n\n", "\n", "。"]
    return cfg


def NormalizeLineEndings(text: str) -> str:
    if "\r" not in text:
        return text
    return text.replace("\r\n", "\n").replace("\r", "\n")


def DeriveParentChildConfigs(
    base: SplitterConfig, parent_size: int, child_size: int
) -> tuple[SplitterConfig, SplitterConfig]:
    if parent_size <= 0:
        parent_size = 4096
    if child_size <= 0:
        child_size = 384
    parent = SplitterConfig(
        chunk_size=parent_size,
        chunk_overlap=base.chunk_overlap,
        separators=list(base.separators),
        strategy=base.strategy,
        languages=list(base.languages),
    )
    child = SplitterConfig(
        chunk_size=child_size,
        chunk_overlap=child_size // 5,
        separators=list(base.separators),
        strategy=base.strategy,
        token_limit=base.token_limit,
        languages=list(base.languages),
    )
    return parent, child


def ensure_defaults(cfg: SplitterConfig) -> SplitterConfig:
    cfg = default_chunk_size_and_overlap(cfg)
    if not cfg.separators:
        cfg.separators = ["\n\n", "\n", "。"]
    if cfg.token_limit > 0:
        char_budget = CharsForTokenLimit(cfg.token_limit, TokenBudgetLanguage(cfg))
        if char_budget > 0 and char_budget < cfg.chunk_size:
            cfg.chunk_size = char_budget
    if cfg.chunk_size > 0 and cfg.chunk_overlap > cfg.chunk_size // 2:
        cfg.chunk_overlap = cfg.chunk_size // 2
    return cfg


def merge_breadcrumbs(parent: str, child: str) -> str:
    if not parent:
        return child
    if not child:
        return parent
    parent_lines = parent.split("\n")
    child_lines = child.split("\n")
    if (
        parent_lines
        and child_lines
        and parent_lines[-1].strip() == child_lines[0].strip()
    ):
        child_lines = child_lines[1:]
    if not child_lines:
        return parent
    return parent + "\n" + "\n".join(child_lines)


def resolve_chain_with_profile(
    text: str, cfg: SplitterConfig
) -> tuple[list[str], Optional[DocProfile]]:
    strategy = cfg.strategy or ""
    if strategy == StrategyHeading:
        return [TierHeading, TierLegacy], None
    if strategy == StrategyHeuristic:
        return [TierHeuristic, TierLegacy], None
    if strategy == StrategyRecursive:
        return [TierLegacy], None
    if strategy in (StrategyLegacy, ""):
        return [TierLegacy], None
    # auto 或未知策略：走画像
    profile = ProfileDocument(text)
    return SelectStrategy(profile), profile


def _run_tier(
    tier: str, text: str, cfg: SplitterConfig, profile: Optional[DocProfile]
) -> list[Chunk]:
    if tier == TierHeading:
        return split_by_headings_impl(text, cfg, profile)
    if tier == TierHeuristic:
        return split_by_heuristics_impl(text, cfg, profile)
    return SplitText(text, cfg)


def Split(text: str, cfg: SplitterConfig) -> list[Chunk]:
    if not text:
        return []
    cfg = ensure_defaults(cfg)
    chain, profile = resolve_chain_with_profile(text, cfg)
    total_chars = len(text)
    budget = token_rune_budget(cfg)

    last_out: list[Chunk] | None = None
    for i, tier in enumerate(chain):
        out = _run_tier(tier, text, cfg, profile)
        if budget > 0:
            out = enforce_chunk_budget(out, budget)
        v = ValidateChunks(out, total_chars, cfg.chunk_size)
        if v.ok:
            return out
        if tier == TierLegacy and i == len(chain) - 1:
            last_out = out
    if last_out is not None:
        return last_out
    return SplitText(text, cfg)


def SplitWithDiagnostics(
    text: str, cfg: SplitterConfig
) -> tuple[list[Chunk], Diagnostics]:
    diag = Diagnostics(selected_tier=TierLegacy)
    if not text:
        return [], diag
    cfg = ensure_defaults(cfg)
    chain, profile = resolve_chain_with_profile(text, cfg)
    budget = token_rune_budget(cfg)
    diag.tier_chain = list(chain)
    diag.profile = profile
    total_chars = len(text)

    last_out: list[Chunk] | None = None
    last_tier = TierLegacy
    for i, tier in enumerate(chain):
        out = _run_tier(tier, text, cfg, profile)
        if budget > 0:
            out = enforce_chunk_budget(out, budget)
        v = ValidateChunks(out, total_chars, cfg.chunk_size)
        if v.ok:
            diag.selected_tier = tier
            return out, diag
        diag.rejected.append(TierRejection(tier=tier, reason=v.reason))
        if tier == TierLegacy and i == len(chain) - 1:
            last_out = out
            last_tier = tier
    if last_out is not None:
        diag.selected_tier = last_tier
        return last_out, diag
    return SplitText(text, cfg), diag


def SplitParentChild(
    text: str, parent_cfg: SplitterConfig, child_cfg: SplitterConfig
) -> ParentChildResult:
    result, _ = _split_parent_child(text, parent_cfg, child_cfg, False)
    return result


def SplitParentChildWithDiagnostics(
    text: str, parent_cfg: SplitterConfig, child_cfg: SplitterConfig
) -> tuple[ParentChildResult, Diagnostics]:
    return _split_parent_child(text, parent_cfg, child_cfg, True)


def _split_parent_child(
    text: str,
    parent_cfg: SplitterConfig,
    child_cfg: SplitterConfig,
    with_diagnostics: bool,
) -> tuple[ParentChildResult, Optional[Diagnostics]]:
    parent_cfg = ensure_defaults(parent_cfg)
    child_cfg = ensure_defaults(child_cfg)

    diag: Optional[Diagnostics] = None
    if with_diagnostics:
        parents, diag = SplitWithDiagnostics(text, parent_cfg)
    else:
        parents = Split(text, parent_cfg)
    if not parents:
        return ParentChildResult(), diag

    new_parents: list[Chunk] = []
    children: list[ChildChunk] = []
    child_seq = 0
    budget = token_rune_budget(child_cfg)
    for parent in parents:
        subs = map_children_to_source(parent, Split(parent.content, child_cfg))
        for i in range(len(subs)):
            subs[i].context_header = merge_breadcrumbs(
                parent.context_header, subs[i].context_header
            )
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
    return ParentChildResult(parents=new_parents, children=children), diag
