# -*- coding: utf-8 -*-
"""风险分档含义与本条依据说明。"""

from __future__ import annotations

from duty_engine.severity import (
    SEVERITY_MEANING,
    explain_severity,
    explain_severity_for_finding,
    strip_severity_meaning_prefix,
)


def test_severity_meaning_covers_bands():
    assert "优先处理" in SEVERITY_MEANING["red"]
    assert "复核" in SEVERITY_MEANING["yellow"]
    assert "提示" in SEVERITY_MEANING["green"]


def test_explain_returns_only_case_reason():
    text = explain_severity(
        severity="red",
        confidence="high",
        departments=["甲局", "乙局"],
        model_reason="两家都写主责，出事难追责",
    )
    assert "两家都写主责" in text
    assert not text.startswith("红档")
    assert "本条依据" not in text


def test_strip_old_wrapped_reason():
    raw = (
        "黄档（需复核）：需要改写或人工再看，但暂不至于立刻造成重大定责风险。"
        " 本条依据：协调对象和事项范围均不明确，履职时易推诿。"
    )
    only = strip_severity_meaning_prefix(raw)
    assert "协调对象和事项范围均不明确" in only
    assert "黄档" not in only
    assert "本条依据" not in only


def test_explain_fallback_for_overlap_red():
    text = explain_severity(
        severity="red",
        confidence="high",
        departments=["县市场监督管理局", "县住房和城乡建设局"],
        evidence_text="本局主责对「对违规设置户外广告牌匾行为的查处」实施行政处罚。" * 2,
        category="overlap",
    )
    assert "县市场监督管理局" in text
    assert not text.startswith("红档")


def test_explain_for_finding_strips_stored_shell():
    text = explain_severity_for_finding(
        {
            "severity": "yellow",
            "confidence": "medium",
            "departments": ["县气象局"],
            "category": "vague",
            "severity_reason": (
                "黄档（需复核）：需要改写或人工再看，但暂不至于立刻造成重大定责风险。"
                " 本条依据：协调对象和事项范围均不明确，履职时易推诿。"
            ),
            "evidence": [{"text": "配合做好有关专项整治等事项"}],
        }
    )
    assert "协调对象和事项范围均不明确" in text
    assert not text.startswith("黄档")
    assert "本条依据" not in text
