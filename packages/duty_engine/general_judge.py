# -*- coding: utf-8 -*-
"""
普适职责判定入口：不绑定具体样例文档。
供联审智能体 mock / assist 调用；底层仍走结构硬规则包。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from common.models import DutyItem
from duty_engine.rules import RuleFinding, StructuralRuleEngine


def general_judge(
    items: list[DutyItem],
    *,
    coverage_matters: list[str] | None = None,
    rule_pack: Path | None = None,
) -> list[RuleFinding]:
    """对职责条目做普适结构判定。"""
    engine = StructuralRuleEngine(rule_pack)
    return engine.run(items, framework_matters=coverage_matters, enable_cluster=False)


def findings_as_dicts(findings: list[RuleFinding]) -> list[dict[str, Any]]:
    return [
        {
            "category": f.category,
            "matter": f.matter,
            "summary": f.summary,
            "departments": list(f.departments or []),
            "strategy": f.strategy,
            "confidence": f.confidence,
            "conflict_type": f.conflict_type,
        }
        for f in findings
    ]
