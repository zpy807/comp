from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from common.models import DutyItem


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


LEAD_ROLES = {"主办", "主责"}
SUPPORT_ROLES = {"配合", "协办"}


class StructuralRuleEngine:
    """结构硬规则：不依赖对照框架。"""

    def __init__(self, pack_path: Path | None = None):
        self.pack = self._load_pack(pack_path)

    def _load_pack(self, pack_path: Path | None) -> dict:
        if pack_path and pack_path.exists():
            return yaml.safe_load(pack_path.read_text(encoding="utf-8")) or {}
        return {
            "version": "v1",
            "vague_patterns": [r"有关", r"相关", r"配合做好", r"做好有关", r"加强协作"],
            "upstream_markers": [r"申报", r"呈报"],
            "downstream_markers": [r"审批", r"批复", r"把关", r"审核"],
        }

    def run(self, items: list[DutyItem], framework_matters: list[str] | None = None) -> list[RuleFinding]:
        findings: list[RuleFinding] = []
        findings.extend(self._detect_overlap(items))
        findings.extend(self._detect_suspended(items))
        findings.extend(self._detect_vague(items))
        findings.extend(self._detect_broken_handoff(items))
        if framework_matters:
            findings.extend(self._detect_framework_omission(items, framework_matters))
        return findings

    def _detect_overlap(self, items: list[DutyItem]) -> list[RuleFinding]:
        by_matter: dict[str, list[DutyItem]] = defaultdict(list)
        for item in items:
            if item.role in LEAD_ROLES and item.matter_title:
                by_matter[item.matter_title].append(item)
        out: list[RuleFinding] = []
        for matter, group in by_matter.items():
            depts = sorted({i.department_name for i in group})
            if len(depts) >= 2:
                out.append(
                    RuleFinding(
                        finding_key=f"overlap:{matter}",
                        category="overlap",
                        matter=matter,
                        summary=f"多家均写主责/主办：{'、'.join(depts)}",
                        departments=depts,
                        evidence=[self._evidence(i) for i in group],
                        confidence="high",
                    )
                )
        return out

    def _detect_suspended(self, items: list[DutyItem]) -> list[RuleFinding]:
        by_matter: dict[str, list[DutyItem]] = defaultdict(list)
        for item in items:
            if item.matter_title:
                by_matter[item.matter_title].append(item)
        out: list[RuleFinding] = []
        for matter, group in by_matter.items():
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
                    )
                )
        return out

    def _detect_vague(self, items: list[DutyItem]) -> list[RuleFinding]:
        patterns = [re.compile(p) for p in self.pack.get("vague_patterns", [])]
        out: list[RuleFinding] = []
        for item in items:
            text = item.duty_text or ""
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
                    )
                )
        return out

    def _detect_framework_omission(self, items: list[DutyItem], matters: list[str]) -> list[RuleFinding]:
        titles = {i.matter_title for i in items}
        lead_titles = {i.matter_title for i in items if i.role in LEAD_ROLES}
        out: list[RuleFinding] = []
        for matter in matters:
            if matter not in titles and matter not in lead_titles:
                if not any(matter in t for t in titles):
                    out.append(
                        RuleFinding(
                            finding_key=f"omission:{matter}",
                            category="omission",
                            matter=matter,
                            summary="对照框架易交叉事项无人认领主责",
                            departments=[],
                            evidence=[],
                            strategy="framework_coverage",
                            confidence="medium",
                        )
                    )
        return out

    @staticmethod
    def _evidence(item: DutyItem) -> dict[str, Any]:
        return {
            "department": item.department_name,
            "office": item.office_name,
            "matter": item.matter_title,
            "role": item.role,
            "text": item.duty_text,
            "source_ref": item.source_ref,
        }
