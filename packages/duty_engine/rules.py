from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from common.models import DutyItem
from duty_engine.cluster import cluster_items
from duty_engine.provenance import evidence_from_item


@dataclass
class RuleFinding:
    finding_key: str
    category: str
    matter: str
    summary: str
    departments: list[str] = field(default_factory=list)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    strategy: str = "structural_rules"
    confidence: str = "high"
    conflict_type: str = ""
    cluster_key: str = ""


LEAD_ROLES = {"主办", "主责"}
SUPPORT_ROLES = {"配合", "协办"}


class StructuralRuleEngine:
    """结构硬规则：不依赖对照框架。可选近义聚类后再判重叠/悬空。"""

    def __init__(self, pack_path: Path | None = None):
        self.pack = self._load_pack(pack_path)

    def _load_pack(self, pack_path: Path | None) -> dict:
        if pack_path and pack_path.exists():
            return yaml.safe_load(pack_path.read_text(encoding="utf-8")) or {}
        return {
            "version": "v1",
            "vague_patterns": [
                r"配合做好有关",
                r"做好有关",
                r"配合做好",
                r"有关工作",
                r"有关事项",
                r"相关工作",
                r"加强协作",
            ],
            "vague_exclude_patterns": [
                r"有关法规",
                r"有关规定",
                r"有关制度",
                r"有关文件",
                r"有关要求",
            ],
            "upstream_markers": [r"申报", r"呈报"],
            "downstream_markers": [r"审批", r"批复", r"把关", r"审核"],
            "enable_synonym_cluster": True,
            "synonym_threshold": 0.55,
            "coverage_adjacency": [
                {
                    "missing_matter": "营区消防设施维护与演练组织",
                    "present_any": ["营区供水", "营区供电", "供水供电"],
                    "absent_all": ["消防"],
                    "hint": "已有营区水电保障，未见消防设施维护与演练主责",
                },
                {
                    "missing_matter": "办公区应急电源保障",
                    "present_any": ["办公区供电", "供电保障", "供电设施"],
                    "absent_all": ["应急电源", "备用电源", "UPS"],
                    "hint": "已有办公区供电保障，未见应急电源保障主责",
                },
            ],
        }

    def run(
        self,
        items: list[DutyItem],
        framework_matters: list[str] | None = None,
        *,
        enable_cluster: bool | None = None,
    ) -> list[RuleFinding]:
        # 双通道时：结构硬闸默认精确分组；近义交给语义通道
        if enable_cluster is None:
            enable_cluster = bool(self.pack.get("enable_synonym_cluster", False))
        threshold = float(self.pack.get("synonym_threshold", 0.55))
        clusters = cluster_items(items, threshold=threshold, enabled=enable_cluster)

        findings: list[RuleFinding] = []
        findings.extend(self._detect_overlap(clusters))
        findings.extend(self._detect_suspended(clusters))
        # RACI 式真空：精确事项组上 0 主责（对标 Squillify/Agensi 缺 A）
        exact = cluster_items(items, enabled=False)
        findings.extend(self._detect_vacuum(exact))
        findings.extend(self._detect_vague(items))
        findings.extend(self._detect_broken_handoff(items))
        findings.extend(self._detect_coverage_adjacency(items))
        if framework_matters:
            findings.extend(self._detect_framework_omission(items, framework_matters))
        return findings

    def _detect_overlap(self, clusters: dict[str, list[DutyItem]]) -> list[RuleFinding]:
        out: list[RuleFinding] = []
        for matter, group in clusters.items():
            leads = [i for i in group if i.role in LEAD_ROLES]
            depts = sorted({i.department_name for i in leads})
            if len(depts) >= 2:
                conflict_type = self._classify_conflict(leads)
                out.append(
                    RuleFinding(
                        finding_key=f"overlap:{matter}",
                        category="overlap",
                        matter=matter,
                        summary=f"多家均写主责/主办（{conflict_type}）：{'、'.join(depts)}",
                        departments=depts,
                        evidence=[self._evidence(i) for i in leads],
                        confidence="high",
                        conflict_type=conflict_type,
                        cluster_key=matter,
                    )
                )
        return out

    def _classify_conflict(self, leads: list[DutyItem]) -> str:
        """冲突分型：吸收 Leena 政策冲突思路，改成职责域白话标签。"""
        texts = [(i.duty_text or "") + (i.matter_title or "") for i in leads]
        soft = re.compile(r"原则上|一般情况|除外|特殊情况|除.*外")
        hard = re.compile(r"一律|必须|不得|严禁")
        if any(soft.search(t) for t in texts) and any(hard.search(t) for t in texts):
            return "一般要求与例外未写清"
        if any("审批" in t or "把关" in t for t in texts) and any(
            "拟制" in t or "申报" in t or "组织" in t for t in texts
        ):
            return "流程口径不一致"
        # 标题相同视为主责对立；正文对象词差异大视为范围打架
        titles = {i.matter_title for i in leads}
        if len(titles) == 1:
            return "主责对立"
        return "范围打架"

    def _detect_suspended(self, clusters: dict[str, list[DutyItem]]) -> list[RuleFinding]:
        out: list[RuleFinding] = []
        for matter, group in clusters.items():
            leads = [i for i in group if i.role in LEAD_ROLES]
            supports = [i for i in group if i.role in SUPPORT_ROLES]
            if supports and not leads:
                depts = sorted({i.department_name for i in supports})
                out.append(
                    RuleFinding(
                        finding_key=f"suspended:{matter}",
                        category="suspended",
                        matter=matter,
                        summary="只有配合/协办，没有任何部门写主责",
                        departments=depts,
                        evidence=[self._evidence(i) for i in supports],
                        confidence="high",
                        conflict_type="真空",
                        cluster_key=matter,
                    )
                )
        return out

    def _detect_vacuum(self, clusters: dict[str, list[DutyItem]]) -> list[RuleFinding]:
        """
        RACI 真空：同一事项有条目，但 0 个主责、也没有配合边。
        多家都写「不明」时标难落责；单条角色不明交给写不清/图谱 orphan，避免叠报。
        """
        out: list[RuleFinding] = []
        for matter, group in clusters.items():
            if not matter or matter.startswith("empty:"):
                continue
            leads = [i for i in group if i.role in LEAD_ROLES]
            supports = [i for i in group if i.role in SUPPORT_ROLES]
            unclear = [
                i
                for i in group
                if (i.role or "不明") in {"不明", "", "未明确"} and i.role not in LEAD_ROLES | SUPPORT_ROLES
            ]
            depts = sorted({i.department_name for i in group})
            if leads or supports:
                continue
            if len(depts) < 2 and len(unclear) <= 1:
                continue
            out.append(
                RuleFinding(
                    finding_key=f"hard_to_assign:{matter}",
                    category="hard_to_assign",
                    matter=matter,
                    summary=f"事项「{matter}」无人写主责（真空），涉及 {len(depts)} 个部门",
                    departments=depts,
                    evidence=[self._evidence(i) for i in group],
                    confidence="high",
                    conflict_type="真空",
                    cluster_key=matter,
                )
            )
        return out

    def _detect_vague(self, items: list[DutyItem]) -> list[RuleFinding]:
        patterns = [re.compile(p) for p in self.pack.get("vague_patterns", [])]
        excludes = [re.compile(p) for p in self.pack.get("vague_exclude_patterns", [])]
        out: list[RuleFinding] = []
        for item in items:
            text = item.duty_text or ""
            if excludes and any(p.search(text) for p in excludes):
                # 「有关法规/规定」等限定语不算空话
                continue
            if any(p.search(text) for p in patterns):
                out.append(
                    RuleFinding(
                        finding_key=f"vague:{item.department_name}:{item.matter_title}:{item.id}",
                        category="vague",
                        matter=item.matter_title,
                        summary=f"表述含糊：{text[:80]}",
                        departments=[item.department_name],
                        evidence=[self._evidence(item)],
                        confidence="medium",
                    )
                )
        return out

    def _detect_broken_handoff(self, items: list[DutyItem]) -> list[RuleFinding]:
        up_re = [re.compile(p) for p in self.pack.get("upstream_markers", [])]
        down_re = [re.compile(p) for p in self.pack.get("downstream_markers", [])]
        out: list[RuleFinding] = []

        def has_marker(text: str, markers: list[re.Pattern]) -> bool:
            return any(m.search(text) for m in markers)

        upstream_items = [
            i
            for i in items
            if has_marker(i.matter_title + i.duty_text, up_re)
            and not has_marker(i.matter_title + i.duty_text, down_re)
        ]
        for item in upstream_items:
            stem = re.sub(r"(申报|呈报)", "", item.matter_title).strip() or item.matter_title
            has_down = False
            for other in items:
                blob = other.matter_title + other.duty_text
                related = bool(stem) and (stem in other.matter_title or stem in blob)
                if related and has_marker(blob, down_re):
                    has_down = True
                    break
            if not has_down:
                out.append(
                    RuleFinding(
                        finding_key=f"broken_handoff:{stem}",
                        category="broken_handoff",
                        matter=stem,
                        summary=f"有申报/呈报，未见审批/批复/把关（事项：{item.matter_title}）",
                        departments=[item.department_name],
                        evidence=[self._evidence(item)],
                        confidence="high",
                        conflict_type="流程口径不一致",
                    )
                )
        return out

    def _detect_coverage_adjacency(self, items: list[DutyItem]) -> list[RuleFinding]:
        """邻接覆盖：已有相关事项线索，但目标事项无人写——不依赖框架挂载。"""
        rules = self.pack.get("coverage_adjacency") or []
        if not rules:
            return []
        blobs = [(i.matter_title or "") + (i.duty_text or "") for i in items]
        titles = {i.matter_title or "" for i in items}
        corpus = "\n".join(blobs)
        out: list[RuleFinding] = []
        for rule in rules:
            missing = (rule.get("missing_matter") or "").strip()
            if not missing:
                continue
            if missing in titles or any(missing in t for t in titles):
                continue
            present_any = rule.get("present_any") or []
            absent_all = rule.get("absent_all") or []
            if present_any and not any(p in corpus for p in present_any):
                continue
            if absent_all and any(a in corpus for a in absent_all):
                continue
            hint = rule.get("hint") or f"相关事项已出现，但未见「{missing}」主责"
            clue_items = [
                i
                for i in items
                if any(p in ((i.matter_title or "") + (i.duty_text or "")) for p in present_any)
            ]
            out.append(
                RuleFinding(
                    finding_key=f"omission:{missing}",
                    category="omission",
                    matter=missing,
                    summary=f"覆盖遗漏：{hint}",
                    departments=sorted({i.department_name for i in clue_items}),
                    evidence=[self._evidence(i) for i in clue_items[:4]],
                    strategy="coverage_adjacency",
                    confidence="medium",
                )
            )
        return out

    def _detect_framework_omission(self, items: list[DutyItem], matters: list[str]) -> list[RuleFinding]:
        """工作覆盖清单增强遗漏：事项无人认领主责。"""
        out: list[RuleFinding] = []
        seen: set[str] = set()
        for matter in matters:
            matter = (matter or "").strip()
            if not matter:
                continue
            has_lead = any(
                i.role in LEAD_ROLES
                and (
                    i.matter_title == matter
                    or matter in (i.matter_title or "")
                    or matter in (i.duty_text or "")
                )
                for i in items
            )
            if has_lead:
                continue
            key = f"omission:coverage:{matter}"
            if key in seen:
                continue
            seen.add(key)
            out.append(
                RuleFinding(
                    finding_key=key,
                    category="omission",
                    matter=matter,
                    summary="工作覆盖检查：常见应有人管的事项未见主责认领",
                    departments=[],
                    evidence=[],
                    strategy="coverage_rule",
                    confidence="medium",
                )
            )
        return out

    @staticmethod
    def _evidence(item: DutyItem) -> dict[str, Any]:
        return evidence_from_item(item)
