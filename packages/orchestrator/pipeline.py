from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy.orm import Session

from common.adapters import FrameworkStore, KnowledgeStore, NullFrameworkStore, NullKnowledgeStore
from common.models import AuditBatch, AuditEvent, DutyItem, Finding, OrgScene
from duty_engine.agent_tools import AuditToolRegistry
from duty_engine.fusion import fuse_hits
from duty_engine.llm_suggest import attach_llm_guidance, get_llm_client
from duty_engine.rules import StructuralRuleEngine
from duty_engine.types import StrategyHit
from framework.store import ConfigFrameworkStore


class AuditPipeline:
    """
    企业级 agentic 审核编排：
    预检 → 结构硬闸 → 图谱 → 语义 → 难例 → 融合交叉复核 → 知识补证 → 复核建议 → 升级人工。
    知识库检索只补证据，不当主裁判；机器不定权。
    """

    STAGES = (
        "precheck",
        "structural_rules",
        "graph_check",
        "semantic_cluster",
        "hard_case_scan",
        "fuse",
        "kb_evidence",
        "llm_guidance",
        "escalate",
        "persist",
    )

    def __init__(
        self,
        session: Session,
        rule_pack_path: Path,
        framework_store: FrameworkStore | None = None,
        knowledge_store: KnowledgeStore | None = None,
    ):
        self.session = session
        self.rule_pack_path = rule_pack_path
        self.engine = StructuralRuleEngine(rule_pack_path)
        root = rule_pack_path.parent.parent if rule_pack_path else Path(".")
        default_fw = root / "rules" / "framework_config.yaml"
        self.framework_store = framework_store or (
            ConfigFrameworkStore(default_fw) if default_fw.exists() else NullFrameworkStore()
        )
        self.knowledge_store = knowledge_store or NullKnowledgeStore()
        self.tools = AuditToolRegistry(session, self.engine)

    def run_batch(self, batch_id: int, actor: str = "system") -> list[Finding]:
        batch = self.session.get(AuditBatch, batch_id)
        if batch is None:
            raise ValueError(f"batch not found: {batch_id}")
        scene = self.session.get(OrgScene, batch.scene_id)
        assert scene is not None

        items = list(self.session.query(DutyItem).filter_by(batch_id=batch_id).all())
        trace: list[dict] = []
        all_hits: list[StrategyHit] = []

        # —— 1. 预检 ——
        precheck = self.tools.run("precheck", batch_id=batch_id, scene_code=scene.code)
        batch.precheck_report = precheck
        trace.append({"stage": "precheck", "ready": precheck.get("ready"), "issues": precheck.get("issues")})
        if not precheck.get("ready"):
            batch.status = "ingested"
            batch.pipeline_trace = trace
            self.session.add(
                AuditEvent(
                    batch_id=batch_id,
                    actor=actor,
                    action="pipeline_blocked_precheck",
                    detail=precheck,
                )
            )
            self.session.flush()
            # 无条目时不产出假结论
            self.session.query(Finding).filter_by(batch_id=batch_id).delete()
            return []

        mounted = bool(scene.framework_mounted and self.framework_store.is_mounted(scene.code))
        batch.framework_mounted = mounted
        batch.framework_version = self.framework_store.get_effective_version(scene.code) if mounted else None
        framework_matters = (
            self.framework_store.list_easy_cross_matters(scene.code) if mounted else None
        )

        # —— 2. 结构硬闸（精确、可复现）——
        structural = self.tools.run(
            "structural_rules", items=items, framework_matters=framework_matters
        )
        all_hits.extend(structural)
        trace.append(
            {
                "stage": "structural_rules",
                "hits": len(structural),
                "categories": sorted({h.category for h in structural}),
            }
        )

        # —— 3. 图谱通道 ——
        graph_hits = self.tools.run("graph_check", items=items)
        all_hits.extend(graph_hits)
        trace.append({"stage": "graph_check", "hits": len(graph_hits)})

        # —— 4. 语义近义通道 ——
        semantic_hits = self.tools.run("semantic_cluster", items=items)
        all_hits.extend(semantic_hits)
        trace.append({"stage": "semantic_cluster", "hits": len(semantic_hits)})

        # —— 5. 难例通道 ——
        hard_hits = self.tools.run("hard_case_scan", items=items)
        all_hits.extend(hard_hits)
        trace.append({"stage": "hard_case_scan", "hits": len(hard_hits)})

        # —— 6. 交叉融合 ——
        fused = fuse_hits(all_hits)
        trace.append(
            {
                "stage": "fuse",
                "fused": len(fused),
                "red": sum(1 for f in fused if f.severity == "red"),
                "yellow": sum(1 for f in fused if f.severity == "yellow"),
                "needs_human": sum(1 for f in fused if f.needs_human),
            }
        )

        # —— 7. 知识库补证据（不当裁判）——
        for ff in fused:
            kb_ev = self.tools.run(
                "kb_evidence",
                knowledge_store=self.knowledge_store,
                scene_code=scene.code,
                matter=ff.matter,
                limit=3,
            )
            if kb_ev:
                ff.evidence = list(ff.evidence or []) + kb_ev
                if "kb" not in ff.channels:
                    ff.channels = list(ff.channels) + ["kb"]
                ff.strategy_trace = list(ff.strategy_trace or []) + [
                    {"channel": "kb", "strategy": "supplement_only", "confidence": "n/a", "score": 0}
                ]
        trace.append({"stage": "kb_evidence", "applied": True})

        # —— 8. 复核建议 / 可选模型 ——
        llm_on = os.getenv("DUTY_LLM_ENABLED", "0") in {"1", "true", "True"}
        attach_llm_guidance(fused, get_llm_client())
        batch.model_version = (
            os.getenv("DUTY_LLM_MODEL", "enterprise-heuristic-v1") if llm_on else "guidance-heuristic"
        )
        trace.append({"stage": "llm_guidance", "llm_enabled": llm_on})

        # —— 9. 升级人工：红/中低置信强制 pending ——
        esc = self.tools.run("escalate_human", fused_findings=fused)
        trace.append({"stage": "escalate", "escalated": esc.get("escalated", 0)})

        # —— 10. 落库 ——
        self.session.query(Finding).filter_by(batch_id=batch_id).delete()
        saved: list[Finding] = []
        for ff in fused:
            finding = Finding(
                batch_id=batch_id,
                finding_key=ff.finding_key,
                category=ff.category,
                matter=ff.matter,
                summary=ff.summary,
                departments=ff.departments,
                evidence=ff.evidence,
                strategy=ff.strategy,
                confidence=ff.confidence,
                conflict_type=ff.conflict_type,
                cluster_key=ff.cluster_key,
                llm_suggestion=ff.llm_suggestion,
                severity=ff.severity,
                review_hint=ff.review_hint,
                strategy_trace=ff.strategy_trace,
                channels=ff.channels,
                needs_human=ff.needs_human,
                human_status="pending",
            )
            self.session.add(finding)
            saved.append(finding)

        batch.status = "reviewed_machine"
        batch.pipeline_trace = trace
        self.session.add(
            AuditEvent(
                batch_id=batch_id,
                actor=actor,
                action="agentic_pipeline_run",
                detail={
                    "item_count": len(items),
                    "finding_count": len(saved),
                    "framework_mounted": mounted,
                    "framework_version": batch.framework_version,
                    "rule_pack_version": batch.rule_pack_version,
                    "model_version": batch.model_version,
                    "stages": [s["stage"] for s in trace],
                    "tools": [t["name"] for t in self.tools.list_tools()],
                    "severity": {
                        "red": sum(1 for f in saved if f.severity == "red"),
                        "yellow": sum(1 for f in saved if f.severity == "yellow"),
                    },
                },
            )
        )
        self.session.flush()
        return saved
