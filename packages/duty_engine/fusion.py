"""双通道交叉复核与置信度融合。"""

from __future__ import annotations

from collections import defaultdict
from typing import Iterable

from duty_engine.provenance import enrich_evidence
from duty_engine.severity import build_review_hint, explain_severity, pick_severity
from duty_engine.types import FusedFinding, StrategyHit

CHANNEL_WEIGHT = {
    "structural": 1.0,
    "agent": 0.98,  # 联审智能体主通道
    "graph": 0.95,
    "semantic": 0.8,
    "framework": 0.75,  # 旧通道名，兼容
    "coverage": 0.75,  # 工作覆盖检查
    "llm": 0.55,
    "kb": 0.0,  # 只补证据，不参与裁判权重
}


def _norm_key(hit: StrategyHit) -> str:
    # 同类问题归并：category + 规范化 matter
    matter = (hit.matter or "").strip()
    return f"{hit.category}|{matter}|{hit.finding_key.split(':')[0]}"


def fuse_hits(hits: Iterable[StrategyHit]) -> list[FusedFinding]:
    """
    同一问题多通道命中 → 提置信度；
    仅语义/LLM 单通道 → 降置信度并强制人审；
    结构+图谱同时命中 → 高置信、可标红。
    """
    buckets: dict[str, list[StrategyHit]] = defaultdict(list)
    for h in hits:
        buckets[_norm_key(h)].append(h)

    fused: list[FusedFinding] = []
    for _, group in buckets.items():
        channels = sorted({h.channel for h in group})
        # 裁判通道（排除 kb）
        judge = [h for h in group if h.channel != "kb"]
        if not judge:
            continue

        # 加权分
        score = 0.0
        weight_sum = 0.0
        for h in judge:
            w = CHANNEL_WEIGHT.get(h.channel, 0.5)
            conf_w = {"high": 1.0, "medium": 0.7, "low": 0.4}.get(h.confidence, 0.5)
            score += w * conf_w * h.score
            weight_sum += w
        score = score / weight_sum if weight_sum else 0.0

        hard = {"structural", "graph", "agent"} & set(channels)
        soft_only = not hard and bool({"semantic", "llm"} & set(channels))

        if len(hard) >= 2:
            confidence = "high"
            score = max(score, 0.92)
        elif hard and "semantic" in channels:
            confidence = "high"
            score = max(score, 0.88)
        elif hard:
            confidence = "high" if score >= 0.75 else "medium"
        elif soft_only:
            # 通道已标 medium 时不要再压成 low（否则会被弱重叠过滤器误删）
            if any(h.confidence == "medium" for h in judge) or score >= 0.55:
                confidence = "medium"
            else:
                confidence = "low"
        else:
            confidence = "medium"

        primary = max(judge, key=lambda h: CHANNEL_WEIGHT.get(h.channel, 0.5) * h.score)
        # 合并证据（去重 source_ref）
        evidence = []
        seen = set()
        for h in group:
            for ev in h.evidence or []:
                key = (
                    ev.get("source_ref"),
                    ev.get("department"),
                    ev.get("text", "")[:40],
                    ev.get("type"),
                )
                if key in seen:
                    continue
                seen.add(key)
                evidence.append(enrich_evidence({**ev, "from_channel": h.channel}))

        depts = sorted({d for h in judge for d in (h.departments or [])})
        conflict = next((h.conflict_type for h in judge if h.conflict_type), "")
        cluster = next((h.cluster_key for h in judge if h.cluster_key), primary.cluster_key)

        strategy_trace = [
            {
                "channel": h.channel,
                "strategy": h.strategy or h.channel,
                "confidence": h.confidence,
                "score": h.score,
                "summary": h.summary,
            }
            for h in sorted(judge, key=lambda x: -CHANNEL_WEIGHT.get(x.channel, 0))
        ]

        # 风险等级只认大模型（agent/llm）给出的判定；没有则黄，绝不按问题类型映射
        agent_severities = [
            h.severity
            for h in judge
            if h.channel in {"agent", "llm"} and (h.severity or "").strip()
        ]
        other_severities = [
            h.severity for h in judge if (h.severity or "").strip()
        ]
        severity = pick_severity(agent_severities or other_severities)
        model_reason = next(
            (
                str(getattr(h, "severity_reason", "") or "").strip()
                for h in judge
                if h.channel in {"agent", "llm"}
                and str(getattr(h, "severity_reason", "") or "").strip()
            ),
            "",
        )
        if not model_reason:
            model_reason = next(
                (
                    str(getattr(h, "severity_reason", "") or "").strip()
                    for h in judge
                    if str(getattr(h, "severity_reason", "") or "").strip()
                ),
                "",
            )
        evidence_blob = "；".join(
            str((e or {}).get("text") or "") for e in evidence if isinstance(e, dict)
        )
        ff = FusedFinding(
            finding_key=primary.finding_key,
            category=primary.category,
            matter=primary.matter,
            summary=_compose_summary(primary, channels, confidence),
            departments=depts,
            evidence=evidence,
            strategy="+".join(channels),
            confidence=confidence,
            conflict_type=conflict,
            cluster_key=cluster,
            strategy_trace=strategy_trace,
            channels=channels,
            score=round(score, 3),
            severity=severity,
            severity_reason=explain_severity(
                severity=severity,
                confidence=confidence,
                departments=depts,
                evidence_text=evidence_blob,
                model_reason=model_reason,
                category=primary.category,
            ),
        )
        ff.needs_human = _needs_human(ff, soft_only=soft_only)
        ff.review_hint = build_review_hint(ff)
        fused.append(ff)

    fused = _suppress_cross_category_noise(fused)
    fused = _drop_weak_soft_overlap(fused)

    # 稳定排序：严重度红优先，再按 score
    order = {"red": 0, "yellow": 1, "green": 2}
    fused.sort(key=lambda f: (order.get(f.severity, 9), -f.score, f.category, f.matter))
    return fused


def _matter_norm(matter: str) -> str:
    return (matter or "").strip()


def _suppress_cross_category_noise(fused: list[FusedFinding]) -> list[FusedFinding]:
    """
    同事项既「写不清」又「悬空」：含糊更贴近改稿动作，悬空不再叠挂。
    同事项邻接遗漏与框架遗漏并存时保留一条。
    """
    vague = {_matter_norm(f.matter) for f in fused if f.category == "vague"}
    omission_keys: set[str] = set()
    out: list[FusedFinding] = []
    for f in fused:
        m = _matter_norm(f.matter)
        if f.category == "suspended" and m in vague:
            continue
        if f.category == "omission":
            if m in omission_keys:
                continue
            omission_keys.add(m)
        out.append(f)
    return out


def _drop_weak_soft_overlap(fused: list[FusedFinding]) -> list[FusedFinding]:
    """仅语义/难例、且把握低的重叠：易误报，融合阶段直接丢掉。"""
    out: list[FusedFinding] = []
    for f in fused:
        if f.category != "overlap":
            out.append(f)
            continue
        hard = {"structural", "graph"} & set(f.channels or [])
        if hard:
            out.append(f)
            continue
        if f.confidence == "low":
            continue
        out.append(f)
    return out


def _compose_summary(primary: StrategyHit, channels: list[str], confidence: str) -> str:
    channel_zh = {
        "agent": "智能体联审",
        "llm": "大模型",
        "structural": "结构规则",
        "graph": "图谱检查",
        "semantic": "语义近义",
        "coverage": "覆盖检查",
        "kb": "知识库补证",
        "hard_rule_fallback": "硬规则兜底",
    }
    conf_zh = {
        "high": "把握较高",
        "medium": "把握中等",
        "low": "把握偏低，建议人工再看",
    }
    ch = "、".join(channel_zh.get(c, c) for c in channels) or "未标注来源"
    if len(channels) >= 2:
        how = f"多个检查通道看法一致（{ch}）"
    else:
        how = f"目前主要来自：{ch}"
    conf = conf_zh.get(confidence or "", confidence or "把握未标注")
    return f"{primary.summary}（{how}；{conf}）"


def _needs_human(ff: FusedFinding, *, soft_only: bool) -> bool:
    if soft_only:
        return True
    if ff.confidence in {"medium", "low"}:
        return True
    if ff.severity == "red":
        return True
    if ff.category in {"overlap", "hard_to_assign", "broken_handoff", "conflict"}:
        return True
    # 高置信含糊也可人抽查，但不强制挡定稿
    return ff.confidence != "high"
