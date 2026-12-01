"""分块结果与配置结构（对齐 Go chunker.Chunk / SplitterConfig）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


DEFAULT_CHUNK_SIZE = 512
DEFAULT_CHUNK_OVERLAP = 80

StrategyAuto = "auto"
StrategyHeading = "heading"
StrategyHeuristic = "heuristic"
StrategyRecursive = "recursive"
StrategyLegacy = "legacy"

TierHeading = "heading"
TierHeuristic = "heuristic"
TierLegacy = "legacy"

LangEnglish = "en"
LangGerman = "de"
LangChinese = "zh"
LangMixed = "mixed"


@dataclass
class Chunk:
    content: str = ""
    start: int = 0
    end: int = 0
    seq: int = 0
    context_header: str = ""

    def EmbeddingContent(self) -> str:
        """给 embedding 用的文本：有上下文头就拼在正文前面。"""
        body = (self.content or "").strip()
        if not self.context_header:
            return body
        return f"{self.context_header}\n\n{body}"

    # 小写别名，方便 Python 侧调用
    def embedding_content(self) -> str:
        return self.EmbeddingContent()


@dataclass
class ChildChunk(Chunk):
    parent_index: int = -1


@dataclass
class ParentChildResult:
    parents: list[Chunk] = field(default_factory=list)
    children: list[ChildChunk] = field(default_factory=list)


@dataclass
class SplitterConfig:
    chunk_size: int = 0
    chunk_overlap: int = 0
    separators: list[str] = field(default_factory=list)
    strategy: str = ""
    token_limit: int = 0
    languages: list[str] = field(default_factory=list)


@dataclass
class TierRejection:
    tier: str
    reason: str

    def to_dict(self) -> dict:
        return {"tier": self.tier, "reason": self.reason}


@dataclass
class Diagnostics:
    selected_tier: str = TierLegacy
    tier_chain: list[str] = field(default_factory=list)
    rejected: list[TierRejection] = field(default_factory=list)
    profile: Optional[object] = None

    def to_dict(self) -> dict:
        return {
            "selected_tier": self.selected_tier,
            "tier_chain": list(self.tier_chain),
            "rejected": [r.to_dict() for r in self.rejected],
            "profile": self.profile.to_dict() if self.profile is not None else None,
        }


@dataclass
class ValidationResult:
    ok: bool = False
    reason: str = ""
