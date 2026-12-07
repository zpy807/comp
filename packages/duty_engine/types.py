from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class StrategyHit:
    """单条策略命中，供融合与审计。"""

    finding_key: str
    category: str
    matter: str
    summary: str
    departments: list[str] = field(default_factory=list)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    channel: str = "structural"
    # structural | graph | semantic | llm | framework | agent
    confidence: str = "high"
    # 风险等级：由大模型给出 red|yellow|green；空表示未判定
    severity: str = ""
    # 这一条为什么定成该档（给人看）
    severity_reason: str = ""
    conflict_type: str = ""
    cluster_key: str = ""
    strategy: str = ""
    score: float = 1.0


@dataclass
class FusedFinding:
    finding_key: str
    category: str
    matter: str
    summary: str
    departments: list[str] = field(default_factory=list)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    strategy: str = "multi_strategy"
    confidence: str = "high"
    conflict_type: str = ""
    cluster_key: str = ""
    llm_suggestion: str = ""
    severity: str = "yellow"
    severity_reason: str = ""
    review_hint: str = ""
    strategy_trace: list[dict[str, Any]] = field(default_factory=list)
    channels: list[str] = field(default_factory=list)
    needs_human: bool = True
    score: float = 0.0
