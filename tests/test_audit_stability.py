# -*- coding: utf-8 -*-
"""联审结果稳定性：同材料连跑，问题数不应被模型抽样带偏。"""

from __future__ import annotations

import json
from types import SimpleNamespace

from duty_engine.audit_agent import DutyAuditAgent
from duty_engine.fusion import fuse_hits


class _ScriptedChatClient:
    """按 purpose 返回预设 JSON；可故意在 oneshot 里给出不同遗漏抽样。"""

    def __init__(self, oneshot_payloads: list[list[dict]]):
        self.oneshot_payloads = list(oneshot_payloads)
        self.oneshot_i = 0
        self.model_version = "scripted:test"

    def chat(self, messages, temperature=0.0, max_tokens=0, purpose="", tools=None):
        purpose = purpose or ""
        if "oneshot_recall" in purpose or "focused_" in purpose:
            content = "[]"
        elif purpose == "audit_agent_oneshot":
            rows = self.oneshot_payloads[self.oneshot_i % len(self.oneshot_payloads)]
            self.oneshot_i += 1
            content = json.dumps(rows, ensure_ascii=False)
        else:
            content = "[]"
        return {"choices": [{"message": {"content": content}}]}


def _item(dept: str, matter: str, text: str, role: str = "主责") -> SimpleNamespace:
    return SimpleNamespace(
        id=None,
        department_name=dept,
        office_name="",
        matter_title=matter,
        duty_text=text,
        role=role,
        source_ref=f"{dept}.docx#1",
    )


def test_oneshot_count_stable_despite_flaky_coverage_sampling(monkeypatch):
    monkeypatch.setenv("DUTY_COVERAGE_FINDING_LIMIT", "25")
    monkeypatch.delenv("DUTY_HARD_RULE_ASSIST", raising=False)

    vague_text = "必要时协调有关部门处理相关市场监管保障事项。"
    items = [
        _item("县文化和旅游局", "必要时协调有关部门处理相关市场监管保障事项", vague_text, role="不明"),
        _item(
            "县文化和旅游局",
            "配合做好有关市场监管专项等事项",
            "配合做好有关市场监管专项等事项。",
            role="配合",
        ),
        _item(
            "县教育体育局",
            "对幼儿园年检不合格或者拒不接受年检的处罚",
            "本局主责对「对幼儿园年检不合格或者拒不接受年检的处罚」实施管理或处罚。",
            role="主责",
        ),
    ]
    # 覆盖清单故意做大，模拟权力清单导入后的数百项
    coverage = [
        "中等及以下学校和其他教育机构设置审批",
        "临时占用公共体育场地设施审批",
        "举办健身气功活动及设立站点审批",
        "举办高危险性体育赛事活动许可",
        "受理学生申诉",
        "受理教师申诉",
        "对幼儿园年检不合格或者拒不接受年检的处罚",  # 已有主责，不应进缺口
    ] + [f"虚构覆盖事项{i:03d}" for i in range(40)]

    # 三次 oneshot：分别抽样 0 / 3 / 6 条覆盖遗漏 + 固定或不固定 vague
    run_a = [
        {
            "category": "vague",
            "matter": "必要时协调有关部门处理相关市场监管保障事项",
            "summary": "对象不清",
            "departments": ["县文化和旅游局"],
            "evidence_text": vague_text,
            "confidence": "medium",
            "severity": "yellow",
        }
    ]
    run_b = run_a + [
        {
            "category": "omission",
            "matter": m,
            "summary": f"覆盖缺口：{m}",
            "departments": ["县教育体育局"],
            "evidence_text": m,
            "confidence": "medium",
            "severity": "yellow",
        }
        for m in coverage[:3]
    ]
    run_c = [
        {
            "category": "omission",
            "matter": m,
            "summary": f"覆盖缺口：{m}",
            "departments": ["县教育体育局"],
            "evidence_text": m,
            "confidence": "low",
            "severity": "yellow",
        }
        for m in coverage[:6]
    ]

    client = _ScriptedChatClient([run_a, run_b, run_c])
    counts = []
    cats_list = []
    for _ in range(3):
        agent = DutyAuditAgent(
            items=items,
            rules=[],
            client=client,
            coverage_matters=coverage,
        )
        hits, meta = agent._run_oneshot()
        fused = fuse_hits(hits)
        counts.append(len(fused))
        cats_list.append(sorted(f.category for f in fused))
        assert meta["coverage_mode"] == "aggregate"
        assert meta["coverage_gaps_total"] >= 40
        assert meta["coverage_emitted"] == 1

    assert counts[0] == counts[1] == counts[2], counts
    assert cats_list[0] == cats_list[1] == cats_list[2]
    # 至少含模糊 + 悬空（配合无主责）+ 1 条覆盖汇总
    assert "vague" in cats_list[0]
    assert "omission" in cats_list[0]


def test_coverage_itemized_when_under_limit(monkeypatch):
    monkeypatch.setenv("DUTY_COVERAGE_FINDING_LIMIT", "25")
    items = [
        _item(
            "县教育体育局",
            "对幼儿园年检不合格或者拒不接受年检的处罚",
            "本局主责对「对幼儿园年检不合格或者拒不接受年检的处罚」实施管理或处罚。",
        )
    ]
    coverage = [
        "受理学生申诉",
        "受理教师申诉",
        "临时占用公共体育场地设施审批",
    ]
    client = _ScriptedChatClient([[]])  # 模型什么都不报
    agent = DutyAuditAgent(
        items=items,
        rules=[],
        client=client,
        coverage_matters=coverage,
    )
    hits, meta = agent._run_oneshot()
    assert meta["coverage_mode"] == "itemized"
    assert meta["coverage_emitted"] == 3
    omissions = [h for h in hits if h.category == "omission"]
    assert len(omissions) == 3
    assert sorted(h.matter for h in omissions) == sorted(coverage)


def test_mock_path_also_stable_with_large_coverage(monkeypatch):
    monkeypatch.setenv("DUTY_AUDIT_AGENT_MODE", "mock")
    monkeypatch.setenv("DUTY_COVERAGE_FINDING_LIMIT", "10")
    from duty_engine.remote_llm import MockDutyLlmClient

    items = [
        _item(
            "甲局",
            "配合做好有关专项整治等事项",
            "配合做好有关专项整治等事项。",
            role="配合",
        )
    ]
    coverage = [f"应覆盖事项{i:02d}" for i in range(30)]
    agent = DutyAuditAgent(
        items=items,
        rules=[],
        client=MockDutyLlmClient(),
        coverage_matters=coverage,
    )
    hits1, meta1 = agent.run()
    agent2 = DutyAuditAgent(
        items=items,
        rules=[],
        client=MockDutyLlmClient(),
        coverage_matters=coverage,
    )
    hits2, meta2 = agent2.run()
    assert len(hits1) == len(hits2)
    assert meta1["coverage_mode"] == meta2["coverage_mode"] == "aggregate"
    assert meta1["emitted"] == meta2["emitted"]
