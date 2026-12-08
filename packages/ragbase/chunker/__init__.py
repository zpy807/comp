"""Ragbase 分块包（对齐 Go internal/infrastructure/chunker）。

公开入口：
- Split / SplitWithDiagnostics
- SplitParentChild / SplitParentChildWithDiagnostics
- NormalizeSplitterConfig / NormalizeLineEndings / DeriveParentChildConfigs
- ProfileDocument / ValidateChunks / ApproxTokenCount / DetectLanguage / CharsForTokenLimit
- build_splitter_config_from_chunking
"""

from ragbase.chunker.config import build_splitter_config_from_chunking
from ragbase.chunker.profiler import DocProfile, ProfileDocument, SelectStrategy
from ragbase.chunker.strategy import (
    DeriveParentChildConfigs,
    NormalizeLineEndings,
    NormalizeSplitterConfig,
    Split,
    SplitParentChild,
    SplitParentChildWithDiagnostics,
    SplitWithDiagnostics,
    ensure_defaults,
)
from ragbase.chunker.splitter import DefaultConfig, SplitText, SplitTextParentChild
from ragbase.chunker.tokens import (
    ApproxTokenCount,
    ApproxTokenCountFromRuneLen,
    CharsForTokenLimit,
    DetectLanguage,
)
from ragbase.chunker.types import (
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    ChildChunk,
    Chunk,
    Diagnostics,
    LangChinese,
    LangEnglish,
    LangGerman,
    LangMixed,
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
from ragbase.chunker.validator import ValidateChunks
from ragbase.chunker.budget import TokenBudgetLanguage

__all__ = [
    "DEFAULT_CHUNK_SIZE",
    "DEFAULT_CHUNK_OVERLAP",
    "StrategyAuto",
    "StrategyHeading",
    "StrategyHeuristic",
    "StrategyRecursive",
    "StrategyLegacy",
    "TierHeading",
    "TierHeuristic",
    "TierLegacy",
    "LangEnglish",
    "LangGerman",
    "LangChinese",
    "LangMixed",
    "Chunk",
    "ChildChunk",
    "ParentChildResult",
    "SplitterConfig",
    "Diagnostics",
    "TierRejection",
    "DocProfile",
    "Split",
    "SplitWithDiagnostics",
    "SplitParentChild",
    "SplitParentChildWithDiagnostics",
    "SplitText",
    "SplitTextParentChild",
    "NormalizeSplitterConfig",
    "NormalizeLineEndings",
    "DeriveParentChildConfigs",
    "DefaultConfig",
    "ProfileDocument",
    "SelectStrategy",
    "ValidateChunks",
    "ApproxTokenCount",
    "ApproxTokenCountFromRuneLen",
    "DetectLanguage",
    "CharsForTokenLimit",
    "TokenBudgetLanguage",
    "build_splitter_config_from_chunking",
    "ensure_defaults",
]
