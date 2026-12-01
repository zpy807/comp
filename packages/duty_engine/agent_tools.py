"""审核 Agent 工具注册表：编排器按阶段调工具，不靠一次模型端到端下结论。"""

from __future__ import annotations

from typing import Any, Callable

from sqlalchemy.orm import Session

from duty_engine.graph import DutyGraphEngine
from duty_engine.llm_suggest import hard_case_semantic_hits, structural_hits_from_rule_findings
from duty_engine.precheck import run_precheck
from duty_engine.rules import StructuralRuleEngine
from duty_engine.semantic import SemanticChannel
from duty_engine.types import StrategyHit


class AuditToolRegistry:
    def __init__(self, session: Session, rule_engine: StructuralRuleEngine):
        self.session = session
        self.rule_engine = rule_engine
        self.graph = DutyGraphEngine()
        self.semantic = SemanticChannel()
        self._tools: dict[str, Callable[..., Any]] = {
            "precheck": self.precheck,
            "structural_rules": self.structural_rules,
            "graph_check": self.graph_check,
            "semantic_cluster": self.semantic_cluster,
            "hard_case_scan": self.hard_case_scan,
            "kb_evidence": self.kb_evidence,
            "cross_validate": self.cross_validate,
            "escalate_human": self.escalate_human,
            "draft_report": self.draft_report,
            "change_impact": self.change_impact,
        }

    def list_tools(self) -> list[dict[str, str]]:
        return [
            {"name": "precheck", "kind": "read", "desc": "接入预检：名录/拆条/OCR提示"},
            {"name": "structural_rules", "kind": "judge", "desc": "结构硬规则（可复现主裁判）"},
            {"name": "graph_check", "kind": "judge", "desc": "部门—事项—角色关系核对"},
            {"name": "semantic_cluster", "kind": "judge", "desc": "向量近义聚类后再判重叠/悬空"},
            {"name": "hard_case_scan", "kind": "judge", "desc": "难例近义争主探测"},
            {"name": "kb_evidence", "kind": "evidence", "desc": "知识库补证据（不当裁判）"},
            {"name": "cross_validate", "kind": "judge", "desc": "双通道交叉复核融合"},
            {"name": "escalate_human", "kind": "human", "desc": "低置信/高风险升级人工"},
            {"name": "draft_report", "kind": "write_safe", "desc": "起草内部审核报告初稿"},
            {"name": "change_impact", "kind": "read", "desc": "职责变更影响分析"},
        ]

    def run(self, name: str, **kwargs: Any) -> Any:
        if name not in self._tools:
            raise ValueError(f"unknown audit tool: {name}")
        return self._tools[name](**kwargs)

    def precheck(self, *, batch_id: int, scene_code: str) -> dict:
        return run_precheck(self.session, batch_id, scene_code)

    def structural_rules(self, *, items, framework_matters=None) -> list[StrategyHit]:
        rfs = self.rule_engine.run(items, framework_matters=framework_matters, enable_cluster=False)
        return structural_hits_from_rule_findings(rfs)

    def graph_check(self, *, items) -> list[StrategyHit]:
        return self.graph.run(items)

    def semantic_cluster(self, *, items) -> list[StrategyHit]:
        return self.semantic.run(items)

    def hard_case_scan(self, *, items) -> list[StrategyHit]:
        return hard_case_semantic_hits(items)

    def kb_evidence(self, *, knowledge_store, scene_code: str, matter: str, limit: int = 3) -> list[dict]:
        if knowledge_store is None or not matter:
            return []
        hits = knowledge_store.search(scene_code, matter, limit=limit) or []
        return [{"knowledge_hits": hits, "role": "supplement_only", "from_channel": "kb"}]

    def cross_validate(self, *, hits):
        from duty_engine.fusion import fuse_hits

        return fuse_hits(hits)

    def escalate_human(self, *, fused_findings) -> dict:
        escalated = []
        for ff in fused_findings:
            if ff.needs_human or ff.severity == "red" or ff.confidence != "high":
                ff.needs_human = True
                escalated.append(ff.finding_key)
        return {"escalated": len(escalated), "keys": escalated[:50]}

    def draft_report(self, *, batch_id: int) -> dict:
        from report.builder import ReportBuilder

        md = ReportBuilder(self.session).build_markdown(batch_id)
        return {"markdown": md, "internal_only": True}

    def change_impact(self, *, batch_id: int, matter: str) -> dict:
        from review.service import ReviewService

        return ReviewService(self.session).change_impact(batch_id, matter)
