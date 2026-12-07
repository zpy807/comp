"""关系图谱通道：用关系表表达 部门—事项—角色，查多主责/断链/空白。"""

from __future__ import annotations

from collections import defaultdict

from common.models import DutyItem
from duty_engine.provenance import evidence_from_item
from duty_engine.rules import LEAD_ROLES, SUPPORT_ROLES
from duty_engine.types import StrategyHit


class DutyGraphEngine:
    """首期不做独立图库；内存关系图即可支撑交叉与解释。"""

    def run(self, items: list[DutyItem]) -> list[StrategyHit]:
        # 边：dept --role--> matter
        by_matter: dict[str, list[DutyItem]] = defaultdict(list)
        for item in items:
            if item.matter_title:
                by_matter[item.matter_title].append(item)

        hits: list[StrategyHit] = []
        hits.extend(self._multi_lead(by_matter))
        hits.extend(self._support_without_lead(by_matter))
        hits.extend(self._vacuum(by_matter))
        hits.extend(self._orphan_role(items))
        hits.extend(self._handoff_break(items))
        return hits

    def _multi_lead(self, by_matter: dict[str, list[DutyItem]]) -> list[StrategyHit]:
        out: list[StrategyHit] = []
        for matter, group in by_matter.items():
            leads = [i for i in group if i.role in LEAD_ROLES]
            depts = sorted({i.department_name for i in leads})
            if len(depts) >= 2:
                out.append(
                    StrategyHit(
                        finding_key=f"overlap:{matter}",
                        category="overlap",
                        matter=matter,
                        summary=f"图谱：事项「{matter}」存在多条主办边 → {'、'.join(depts)}",
                        departments=depts,
                        evidence=[self._edge(i) for i in leads],
                        channel="graph",
                        confidence="high",
                        conflict_type="主责对立",
                        cluster_key=matter,
                        strategy="graph_multi_lead",
                        score=0.95,
                    )
                )
        return out

    def _support_without_lead(self, by_matter: dict[str, list[DutyItem]]) -> list[StrategyHit]:
        out: list[StrategyHit] = []
        for matter, group in by_matter.items():
            leads = [i for i in group if i.role in LEAD_ROLES]
            supports = [i for i in group if i.role in SUPPORT_ROLES]
            if supports and not leads:
                depts = sorted({i.department_name for i in supports})
                out.append(
                    StrategyHit(
                        finding_key=f"suspended:{matter}",
                        category="suspended",
                        matter=matter,
                        summary=f"图谱：事项「{matter}」仅有配合边、无主办边",
                        departments=depts,
                        evidence=[self._edge(i) for i in supports],
                        channel="graph",
                        confidence="high",
                        conflict_type="真空",
                        cluster_key=matter,
                        strategy="graph_suspended",
                        score=0.92,
                    )
                )
        return out

    def _vacuum(self, by_matter: dict[str, list[DutyItem]]) -> list[StrategyHit]:
        """无主办边、无配合边，且多家都写了该事项 → 真空（难定责）。"""
        out: list[StrategyHit] = []
        for matter, group in by_matter.items():
            leads = [i for i in group if i.role in LEAD_ROLES]
            supports = [i for i in group if i.role in SUPPORT_ROLES]
            depts = sorted({i.department_name for i in group})
            if leads or supports or len(depts) < 2:
                continue
            out.append(
                StrategyHit(
                    finding_key=f"hard_to_assign:{matter}",
                    category="hard_to_assign",
                    matter=matter,
                    summary=f"图谱：事项「{matter}」无主办边（真空），{len(depts)} 个部门均未落主责",
                    departments=depts,
                    evidence=[self._edge(i) for i in group],
                    channel="graph",
                    confidence="high",
                    conflict_type="真空",
                    cluster_key=matter,
                    strategy="graph_vacuum",
                    score=0.93,
                )
            )
        return out

    def _orphan_role(self, items: list[DutyItem]) -> list[StrategyHit]:
        out: list[StrategyHit] = []
        for item in items:
            if (item.role or "不明") in {"不明", "", "未明确"} and item.matter_title:
                out.append(
                    StrategyHit(
                        finding_key=f"vague:{item.department_name}:{item.matter_title}:role",
                        category="vague",
                        matter=item.matter_title,
                        summary=f"图谱：部门「{item.department_name}」事项角色边缺失（不明）",
                        departments=[item.department_name],
                        evidence=[self._edge(item)],
                        channel="graph",
                        confidence="medium",
                        strategy="graph_orphan_role",
                        score=0.7,
                    )
                )
        return out

    def _handoff_break(self, items: list[DutyItem]) -> list[StrategyHit]:
        """申报→审批链路：有上游边无下游边。"""
        import re

        up = re.compile(r"申报|呈报")
        down = re.compile(r"审批|批复|把关|审核")
        out: list[StrategyHit] = []
        upstream = [
            i
            for i in items
            if up.search((i.matter_title or "") + (i.duty_text or ""))
            and not down.search((i.matter_title or "") + (i.duty_text or ""))
        ]
        for item in upstream:
            stem = re.sub(r"(申报|呈报)", "", item.matter_title or "").strip() or item.matter_title
            has_down = any(
                stem
                and stem in ((o.matter_title or "") + (o.duty_text or ""))
                and down.search((o.matter_title or "") + (o.duty_text or ""))
                for o in items
            )
            if not has_down:
                out.append(
                    StrategyHit(
                        finding_key=f"broken_handoff:{stem}",
                        category="broken_handoff",
                        matter=stem,
                        summary=f"图谱：存在申报边「{item.matter_title}」，未见审批/把关下游边",
                        departments=[item.department_name],
                        evidence=[self._edge(item)],
                        channel="graph",
                        confidence="high",
                        conflict_type="流程口径不一致",
                        strategy="graph_handoff_break",
                        score=0.9,
                    )
                )
        return out

    @staticmethod
    def _edge(item: DutyItem) -> dict:
        return evidence_from_item(item, type="dept_matter_role")
