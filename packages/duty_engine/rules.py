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

# 兜底套话：多家都写「交办的其他任务」不算真空难定责
_CATCHALL_MATTER = re.compile(
    r"(交办的其他任务|交办的其他事项|其他工作任务|承担本级交办)"
)
# 事项名常含「有关部门/申报」等词，判定模糊/衔接时只看书名号外的正文
_QUOTED_SPAN = re.compile(r"「[^」]*」")


def _text_outside_quotes(text: str) -> str:
    return _QUOTED_SPAN.sub(" ", text or "")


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
                r"有关工作(?!人员)",
                r"有关事项",
                r"有关市场",
                r"有关科室",
                r"有关涉农",
                r"有关部门",
                r"有关校园",
                r"有关文旅",
                r"有关社会",
                r"有关卫生",
                r"有关质量",
                r"做好相关工作",
                r"相关事项",
                r"相关警务",
                r"相关服务",
                r"相关专项",
                r"相关部门",
                r"加强协作",
                r"共同负责",
            ],
            "vague_exclude_patterns": [
                r"有关法规",
                r"有关规定",
                r"有关制度",
                r"有关文件",
                r"有关要求",
                r"有关工作人员",
            ],
            "hard_to_assign_patterns": [
                r"相关部门共同负责",
                r"由相关部门共同",
                r"有关部门共同负责",
                r"各部门共同负责",
                r"共同负责",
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
        findings.extend(self._detect_hard_to_assign_text(items))
        findings.extend(self._detect_role_conflict(items))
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
        多家都写「不明」时标难定责；单条角色不明交给写不清/图谱 orphan，避免叠报。
        兜底套话（交办的其他任务等）不报真空。
        """
        out: list[RuleFinding] = []
        for matter, group in clusters.items():
            if not matter or matter.startswith("empty:"):
                continue
            if _CATCHALL_MATTER.search(matter):
                continue
            if all(_CATCHALL_MATTER.search((i.duty_text or "") + (i.matter_title or "")) for i in group):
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
            # 明确的「不得主责」边界句走冲突，不叠报模糊
            if (item.role or "") == "不得主责":
                continue
            # 只看书名号外正文，避免事项名自带「有关部门」误报
            probe = _text_outside_quotes(text)
            if excludes and any(p.search(probe) or p.search(text) for p in excludes):
                # 「有关法规/规定」等限定语不算空话
                continue
            # 规范配合：已点名主责部门时，「本局配合」不算空话
            if self._is_named_support(text):
                continue
            if any(p.search(probe) for p in patterns):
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

    @staticmethod
    def _is_named_support(text: str) -> bool:
        """已写明「由某某局主责、本局配合」的协同句，不当模糊。"""
        if not text:
            return False
        has_named_lead = bool(
            re.search(r"由[^，,。；;]{2,20}(局|委|办|部门)主责", text)
            or re.search(r"[^，,。；;]{2,20}(局|委|办)主责查处", text)
        )
        has_self_support = bool(re.search(r"本局配合|本部门配合|我局配合", text))
        return has_named_lead and has_self_support

    def _detect_hard_to_assign_text(self, items: list[DutyItem]) -> list[RuleFinding]:
        """正文写「共同负责/相关部门」却分不清谁主责。"""
        patterns = [re.compile(p) for p in self.pack.get("hard_to_assign_patterns", [])]
        if not patterns:
            return []
        out: list[RuleFinding] = []
        for item in items:
            text = item.duty_text or ""
            if item.role in LEAD_ROLES:
                continue
            if not any(p.search(text) for p in patterns):
                continue
            out.append(
                RuleFinding(
                    finding_key=f"hard_to_assign:text:{item.department_name}:{item.matter_title}:{item.id}",
                    category="hard_to_assign",
                    matter=item.matter_title or text[:24],
                    summary=f"难定责：写了共同负责但未明确主责部门——{text[:80]}",
                    departments=[item.department_name],
                    evidence=[self._evidence(item)],
                    confidence="high",
                    conflict_type="共同负责未分主次",
                )
            )
        return out

    def _detect_role_conflict(self, items: list[DutyItem]) -> list[RuleFinding]:
        """同一事项既写本局主责，又写不得作为主责。"""
        by_matter: dict[str, list[DutyItem]] = defaultdict(list)
        for item in items:
            title = (item.matter_title or "").strip()
            if not title:
                continue
            by_matter[title].append(item)
        out: list[RuleFinding] = []
        ban_re = re.compile(
            r"不得作为(?:本局|本部门|该局)?主责|"
            r"不得作为(?:本局|本部门)?主办|"
            r"不得由本局作为主责|"
            r"本局不得作为主责|"
            r"不得作为主责部门"
        )
        for matter, group in by_matter.items():
            leads = [i for i in group if i.role in LEAD_ROLES]
            bans = [
                i
                for i in group
                if i.role == "不得主责" or ban_re.search(i.duty_text or "")
            ]
            if not leads or not bans:
                continue
            depts = sorted({i.department_name for i in leads + bans})
            out.append(
                RuleFinding(
                    finding_key=f"conflict:{matter}",
                    category="conflict",
                    matter=matter,
                    summary=f"同一事项既写主责又写不得主责：{matter}",
                    departments=depts,
                    evidence=[self._evidence(i) for i in leads + bans],
                    confidence="high",
                    conflict_type="主责口径自相矛盾",
                    cluster_key=matter,
                )
            )
        return out

    def _detect_broken_handoff(self, items: list[DutyItem]) -> list[RuleFinding]:
        up_re = [re.compile(p) for p in self.pack.get("upstream_markers", [])]
        down_re = [re.compile(p) for p in self.pack.get("downstream_markers", [])]
        out: list[RuleFinding] = []

        def has_marker(text: str, markers: list[re.Pattern]) -> bool:
            # 事项名里的「申报/审批」不算流程衔接信号，只看书名号外正文
            probe = _text_outside_quotes(text)
            return any(m.search(probe) for m in markers)

        upstream_items = [
            i
            for i in items
            if has_marker((i.duty_text or ""), up_re)
            and not has_marker((i.duty_text or ""), down_re)
        ]
        for item in upstream_items:
            stem = re.sub(r"(申报|呈报)", "", item.matter_title).strip() or item.matter_title
            has_down = False
            for other in items:
                blob = other.duty_text or ""
                related = bool(stem) and (
                    stem in (other.matter_title or "") or stem in blob
                )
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
        present_depts = sorted({i.department_name for i in items if i.department_name})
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
                    summary=f"工作覆盖检查：事项「{matter}」未见主责认领",
                    departments=list(present_depts),
                    evidence=[],
                    strategy="coverage_rule",
                    confidence="medium",
                )
            )
        return out

    @staticmethod
    def _evidence(item: DutyItem) -> dict[str, Any]:
        return evidence_from_item(item)
