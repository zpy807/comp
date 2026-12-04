from __future__ import annotations

import os
import re
from typing import Iterable

from common.adapters import LlmClient, NullLlmClient
from common.models import DutyItem
from duty_engine.cluster import jaccard
from duty_engine.types import FusedFinding, StrategyHit


class EnterpriseHeuristicClient:
    """
    内网模型适配器可替换实现。
    默认启发式：只出改写/难例说明，**绝不指定谁该主责**。
    """

    def suggest(self, prompt: str) -> str:
        return self.analyze(prompt).get("suggestion", "")

    def analyze(self, prompt: str) -> dict:
        p = prompt or ""
        if "vague" in p or "含糊" in p or "写不清" in p:
            return {
                "suggestion": "改写模板：〔部门〕对〔对象〕开展〔动作〕，责任角色为主办/配合；避免「有关」「配合做好」空话。",
                "risk": "medium",
                "asks": ["对象是否明确？", "动作是否可检查？", "角色是否写清？"],
            }
        if "overlap" in p or "抢着管" in p or "重叠" in p:
            return {
                "suggestion": "请各方按环节拆分（拟制/审核/执行/监督），各自写清边界；系统只提问、不定权。",
                "risk": "high",
                "asks": ["是否同一对象同一环节？", "能否改成一家主办多家配合？"],
            }
        if "broken" in p or "断裂" in p or "申报" in p:
            return {
                "suggestion": "补下游「审批/把关」职责，或写明申报材料提交给谁、由谁批复。",
                "risk": "high",
                "asks": ["申报之后谁审？", "审完谁下达？"],
            }
        if "suspended" in p or "悬空" in p:
            return {
                "suggestion": "排查是否有别的表述承担了主办；若没有，应退回补写主责部门。",
                "risk": "high",
                "asks": ["是否存在同义主办条目？"],
            }
        return {
            "suggestion": "结合证据链核对原文后，由人确认是否采纳；机器不定权。",
            "risk": "medium",
            "asks": ["证据是否充分？", "是否需退回改稿？"],
        }


def get_llm_client() -> LlmClient:
    """
    建议文案 / 兼容旧调用。
    联审主路径请用 remote_llm.get_duty_chat_client()（支持 chat + tools）。
    """
    from duty_engine.remote_llm import (
        MockDutyLlmClient,
        OpenAICompatibleDutyClient,
        duty_llm_enabled,
        get_duty_chat_client,
    )

    if not duty_llm_enabled():
        return NullLlmClient()
    client = get_duty_chat_client()
    if isinstance(client, (OpenAICompatibleDutyClient, MockDutyLlmClient)):
        return client  # type: ignore[return-value]
    # 无密钥时退回启发式改写（仍可出 review_hint）
    return EnterpriseHeuristicClient()


_STAGE_UP = ("拟制", "编制", "制定", "起草", "申报", "呈报", "组织")
_STAGE_DOWN = ("审批", "批复", "把关", "审核")
_VERB_PAIRS = (
    ("拟制", "编制"),
    ("拟制", "制定"),
    ("编制", "制定"),
    ("组织", "组织实施"),
)


def _title_stem(title: str) -> str:
    t = title or ""
    for a, b in _VERB_PAIRS:
        t = t.replace(a, "").replace(b, "")
    for w in _STAGE_UP + _STAGE_DOWN:
        t = t.replace(w, "")
    return t.strip()


def _alias_boost(a: str, b: str) -> float:
    """动词近义替换后词干相同 → 视为高相似。"""
    sa, sb = _title_stem(a), _title_stem(b)
    if sa and sa == sb and len(sa) >= 4:
        return 0.9
    if sa and sb and (sa in sb or sb in sa) and min(len(sa), len(sb)) >= 4:
        return 0.82
    return 0.0


def _is_stage_complement(a: str, b: str) -> bool:
    """一家偏上游拟制/申报，一家偏下游审批 → 不算争主。"""
    a_up = any(w in a for w in _STAGE_UP)
    b_up = any(w in b for w in _STAGE_UP)
    a_down = any(w in a for w in _STAGE_DOWN)
    b_down = any(w in b for w in _STAGE_DOWN)
    return (a_up and b_down and not a_down) or (b_up and a_down and not b_down)


def hard_case_semantic_hits(items: list[DutyItem], threshold: float = 0.55) -> list[StrategyHit]:
    """
    LLM/难例通道：找出标题不完全相同、但相似度高且多家像主责的组合。
    即使 DUTY_LLM_ENABLED=0 也跑启发式难例探测（可复现）。
    """
    leads = [i for i in items if i.role in {"主办", "主责"} and i.matter_title]
    hits: list[StrategyHit] = []
    used: set[tuple[int, int]] = set()
    for i, a in enumerate(leads):
        for b in leads[i + 1 :]:
            if a.department_name == b.department_name:
                continue
            if a.matter_title == b.matter_title:
                continue
            if _is_stage_complement(a.matter_title, b.matter_title):
                continue
            sim = jaccard(a.matter_title, b.matter_title)
            text_sim = jaccard((a.duty_text or "")[:60], (b.duty_text or "")[:60])
            score = max(sim, text_sim * 0.9, _alias_boost(a.matter_title, b.matter_title))
            if score < threshold:
                continue
            key = tuple(sorted((a.id or 0, b.id or 0)))
            if key in used:
                continue
            used.add(key)
            # 优先用含「拟制」的标题，方便对齐金标事项名
            matter = a.matter_title
            if "拟制" in b.matter_title and "拟制" not in a.matter_title:
                matter = b.matter_title
            elif len(b.matter_title) < len(a.matter_title):
                matter = b.matter_title
            hits.append(
                StrategyHit(
                    finding_key=f"overlap:{matter}",
                    category="overlap",
                    matter=matter,
                    summary=(
                        f"难例通道：〔{a.department_name}〕「{a.matter_title}」与"
                        f"〔{b.department_name}〕「{b.matter_title}」近义且均像主责"
                        f"（相似度 {score:.2f}）"
                    ),
                    departments=sorted({a.department_name, b.department_name}),
                    evidence=[
                        {
                            "department": a.department_name,
                            "matter": a.matter_title,
                            "role": a.role,
                            "text": a.duty_text,
                            "source_ref": a.source_ref,
                        },
                        {
                            "department": b.department_name,
                            "matter": b.matter_title,
                            "role": b.role,
                            "text": b.duty_text,
                            "source_ref": b.source_ref,
                        },
                        {"similarity": round(score, 3), "role": "hard_case_score"},
                    ],
                    channel="llm",
                    confidence="medium",
                    conflict_type="范围打架",
                    cluster_key=matter,
                    strategy="hard_case_near_duplicate",
                    score=score,
                )
            )
    return hits


def attach_llm_guidance(findings: list[FusedFinding], client: LlmClient | None = None) -> None:
    client = client or get_llm_client()
    analyzer = client if isinstance(client, EnterpriseHeuristicClient) else EnterpriseHeuristicClient()
    for f in findings:
        # 始终给复核建议（企业级工作台需要）；真实模型开时可用 client.suggest 覆盖
        analysis = analyzer.analyze(f"{f.category}:{f.summary}")
        tip = ""
        if not isinstance(client, NullLlmClient):
            tip = client.suggest(f"{f.category}:{f.summary}") or analysis.get("suggestion", "")
        else:
            # 模型关：仍用启发式改写建议，标注来源
            tip = analysis.get("suggestion", "")
        f.llm_suggestion = tip
        if analysis.get("asks"):
            f.review_hint = (f.review_hint + " 核查问题：" + "；".join(analysis["asks"])).strip()


def structural_hits_from_rule_findings(rule_findings) -> list[StrategyHit]:
    """把现有 RuleFinding 转成 StrategyHit。"""
    out: list[StrategyHit] = []
    for rf in rule_findings:
        strat = getattr(rf, "strategy", "") or ""
        if strat in {"framework_coverage", "coverage_rule"}:
            channel = "coverage"
        else:
            channel = "structural"
        out.append(
            StrategyHit(
                finding_key=rf.finding_key,
                category=rf.category,
                matter=rf.matter,
                summary=rf.summary,
                departments=list(rf.departments or []),
                evidence=list(rf.evidence or []),
                channel=channel,
                confidence=rf.confidence,
                conflict_type=getattr(rf, "conflict_type", "") or "",
                cluster_key=getattr(rf, "cluster_key", "") or "",
                strategy=getattr(rf, "strategy", "") or "structural_rules",
                score=0.98 if channel == "structural" else 0.8,
            )
        )
    return out
