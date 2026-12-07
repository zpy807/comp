# -*- coding: utf-8 -*-
"""智能体证据整理：按部门分行、去重，不糊成难读长串。"""

from __future__ import annotations

from types import SimpleNamespace

from duty_engine.audit_agent import (
    DutyAuditAgent,
    _format_evidence_line,
    _split_model_evidence_blob,
)
from duty_engine.remote_llm import MockDutyLlmClient


def _item(dept: str, matter: str, text: str, role: str = "主责") -> SimpleNamespace:
    return SimpleNamespace(
        department_name=dept,
        office_name="",
        matter_title=matter,
        duty_text=text,
        role=role,
        source_ref=f"{dept}.docx#row=1",
    )


def test_split_model_evidence_blob_keeps_department():
    blob = (
        "县市场监督管理局：本局主责对「对违规设置户外广告牌匾行为的查处」实施行政处罚。；"
        "县住房和城乡建设局：本局主责对「对违规设置户外广告牌匾行为的查处」实施行政处罚。；"
        "本局主责对「对违规设置户外广告牌匾行为的查处」实施行政处罚。；"
        "本局主责对「对违规设置户外广告牌匾行为的查处」实施行政处罚。"
    )
    parts = _split_model_evidence_blob(blob)
    assert len(parts) == 4
    assert parts[0][0] == "县市场监督管理局"
    assert "户外广告" in parts[0][1]
    assert parts[2][0] == ""


def test_backfill_builds_per_department_evidence_without_dupes():
    matter = "对违规设置户外广告牌匾行为的查处"
    quote = f"本局主责对「{matter}」实施行政处罚。"
    items = [
        _item("县市场监督管理局", matter, quote),
        _item("县住房和城乡建设局", matter, quote),
    ]
    agent = DutyAuditAgent(
        items=items,
        rules=[],
        client=MockDutyLlmClient(),
    )
    messy = (
        f"县市场监督管理局：{quote}；"
        f"县住房和城乡建设局：{quote}；"
        f"{quote}；{quote}"
    )
    row = agent._backfill_row_from_items(
        {
            "category": "overlap",
            "matter": matter,
            "summary": "两家都写主责",
            "departments": ["县市场监督管理局", "县住房和城乡建设局"],
            "evidence_text": messy,
            "confidence": "medium",
            "severity": "red",
        }
    )
    entries = row.get("_evidence_entries") or []
    assert len(entries) == 2
    depts = {e["department"] for e in entries}
    assert depts == {"县市场监督管理局", "县住房和城乡建设局"}
    for e in entries:
        assert e["text"] == quote.rstrip("。")
        assert e.get("source_ref")
    flat = row["evidence_text"]
    assert flat.count("本局主责") == 2
    assert "县市场监督管理局：" in flat
    assert "县住房和城乡建设局：" in flat


def test_emit_from_row_stores_structured_evidence():
    matter = "对违规设置户外广告牌匾行为的查处"
    quote = f"本局主责对「{matter}」实施行政处罚。"
    items = [
        _item("县市场监督管理局", matter, quote),
        _item("县住房和城乡建设局", matter, quote),
    ]
    agent = DutyAuditAgent(items=items, rules=[], client=MockDutyLlmClient())
    agent._emit_from_row(
        {
            "category": "overlap",
            "matter": matter,
            "summary": "同一事项两家主责",
            "departments": ["县市场监督管理局", "县住房和城乡建设局"],
            "evidence_text": f"县市场监督管理局：{quote}；县住房和城乡建设局：{quote}；{quote}",
            "confidence": "high",
            "severity": "red",
        },
        strategy="unit",
    )
    assert len(agent.emitted) == 1
    hit = agent.emitted[0]
    assert len(hit.evidence) == 2
    assert {e.get("department") for e in hit.evidence} == {
        "县市场监督管理局",
        "县住房和城乡建设局",
    }


def test_format_evidence_line():
    assert _format_evidence_line("甲局", "负责某某") == "甲局：负责某某。"
    assert _format_evidence_line("", "负责某某") == "负责某某。"
