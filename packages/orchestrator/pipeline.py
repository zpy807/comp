from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy.orm import Session

from common.adapters import (
    FrameworkStore,
    KnowledgeStore,
    NullFrameworkStore,
    NullKnowledgeStore,
    NullLlmClient,
)
from common.models import (
    AuditBatch,
    AuditEvent,
    AuditReview,
    DutyItem,
    Finding,
    Material,
    OrgScene,
)
from duty_engine.agent_tools import AuditToolRegistry
from duty_engine.audit_agent import label_hard_rule_fallback_hits, run_audit_agent
from duty_engine.fusion import fuse_hits
from duty_engine.llm_suggest import attach_llm_guidance, get_llm_client
from duty_engine.precheck import run_material_precheck
from duty_engine.remote_llm import (
    get_duty_chat_client,
    hard_rule_fallback_enabled,
)
from duty_engine.rules import StructuralRuleEngine
from duty_engine.types import StrategyHit
from framework.store import ConfigFrameworkStore
from knowledge.store import KnowledgeStoreAdapter
from org.service import collect_coverage_matters, load_rules_for_material
from ragbase.logger.llm_logger import log_pipeline_step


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
                severity_reason=getattr(ff, "severity_reason", "") or "",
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

    def run_review(self, review_id: int, actor: str = "system") -> list[Finding]:
        """
        新联审路径：预检后由大模型智能体主审；失败/无模型时可用硬规则显式兜底。
        硬规则代码保留，默认不当主裁判。
        """
        review = self.session.get(AuditReview, review_id)
        if review is None:
            raise ValueError(f"review not found: {review_id}")
        scene = self.session.get(OrgScene, review.scene_id)
        assert scene is not None

        material_ids = [int(x) for x in (review.material_ids or [])]
        materials = (
            list(self.session.query(Material).filter(Material.id.in_(material_ids)).all())
            if material_ids
            else []
        )
        if len(materials) != len(set(material_ids)):
            raise ValueError("部分材料不存在")
        node_ids = {m.org_node_id for m in materials if m.org_node_id}
        if not materials:
            raise ValueError("联审至少需要 1 份材料")
        if not node_ids:
            raise ValueError("材料缺少组织节点归属")

        trace: list[dict] = []
        skipped: list[str] = ["graph_check", "semantic_cluster", "structural_rules_primary"]
        enable_kb = os.getenv("DUTY_KB_EVIDENCE", "0") in {"1", "true", "True"}
        precheck_summary: dict = {}
        for m in materials:
            pc = run_material_precheck(self.session, m.id)
            precheck_summary[str(m.id)] = pc
            if pc.get("status") == "failed":
                review.status = "blocked"
                review.precheck_summary = precheck_summary
                review.pipeline_trace = [{"stage": "precheck", "blocked": True}]
                review.skipped_stages = skipped
                self.session.flush()
                raise ValueError(f"材料预检失败: material_id={m.id}")

        items = (
            list(
                self.session.query(DutyItem)
                .filter(DutyItem.material_id.in_(material_ids))
                .all()
            )
            if material_ids
            else []
        )
        if not items:
            review.status = "blocked"
            review.precheck_summary = precheck_summary
            self.session.flush()
            raise ValueError("勾选材料无职责条目")

        rules_used: list[dict] = []
        matched_rules = []
        seen_rule_ids: set[int] = set()
        for m in materials:
            matched = load_rules_for_material(
                self.session,
                scene_id=scene.id,
                org_node_id=int(m.org_node_id),
                level_type=m.level_type or "department",
            )
            for r in matched:
                if r.id in seen_rule_ids:
                    continue
                seen_rule_ids.add(r.id)
                matched_rules.append(r)
                rules_used.append(
                    {
                        "rule_id": r.id,
                        "rule_key": r.rule_key,
                        "version": r.version,
                        "scope_level": r.scope_level,
                        "scope_dept_ids": list(r.scope_dept_ids or []),
                        "check_type": r.check_type,
                    }
                )
        coverage_matters = collect_coverage_matters(matched_rules)
        review.rules_used = rules_used
        review.coverage_enabled = bool(coverage_matters)
        review.status = "running"
        review.precheck_summary = precheck_summary
        self.session.flush()

        all_hits: list[StrategyHit] = []
        judge_mode = "audit_agent"
        model_version = "off"
        client = get_duty_chat_client()
        store = self.knowledge_store
        if enable_kb and isinstance(store, NullKnowledgeStore):
            try:
                store = KnowledgeStoreAdapter(self.session)
            except Exception:
                store = NullKnowledgeStore()

        agent_error = ""
        try:
            if isinstance(client, NullLlmClient):
                raise RuntimeError("未配置可用大模型（DUTY_LLM_API_KEY / DEEPSEEK_API_KEY）")
            log_pipeline_step(
                "pipeline.run_review.before_agent",
                input_data={
                    "review_id": review_id,
                    "scene": scene.code,
                    "item_count": len(items),
                    "rule_count": len(matched_rules),
                    "coverage_matters": len(coverage_matters),
                    "materials": [m.id for m in materials],
                    "client": getattr(client, "model_version", type(client).__name__),
                },
            )
            agent_hits, agent_meta = run_audit_agent(
                items=items,
                rules=matched_rules,
                client=client,
                structural_engine=self.engine,
                knowledge_store=store,
                scene_code=scene.code,
                coverage_matters=coverage_matters,
            )
            all_hits = list(agent_hits)
            model_version = str(agent_meta.get("model_version") or "audit_agent")
            log_pipeline_step(
                "pipeline.run_review.after_agent",
                output_data={
                    "hit_count": len(all_hits),
                    "hits_preview": [
                        {
                            "category": h.category,
                            "matter": h.matter,
                            "summary": h.summary,
                            "departments": h.departments,
                        }
                        for h in all_hits[:30]
                    ],
                    "agent_meta": agent_meta,
                },
            )
            trace.append({"stage": "audit_agent", "status": "ok", **agent_meta})
            skipped.append("hard_rule_fallback")
            if coverage_matters:
                trace.append(
                    {
                        "stage": "coverage_check",
                        "via": "audit_agent",
                        "matters": len(coverage_matters),
                    }
                )
            else:
                skipped.append("coverage_check")
        except Exception as exc:
            agent_error = str(exc)
            log_pipeline_step(
                "pipeline.run_review.agent_failed",
                error=agent_error,
                extra={"hard_rule_fallback": hard_rule_fallback_enabled()},
            )
            if not hard_rule_fallback_enabled():
                review.status = "blocked"
                review.pipeline_trace = [
                    {"stage": "audit_agent", "status": "failed", "error": agent_error}
                ]
                review.skipped_stages = skipped
                review.model_version = "agent_failed"
                self.session.flush()
                raise ValueError(f"智能体联审失败且未开启硬规则兜底: {agent_error}") from exc
            judge_mode = "hard_rule_fallback"
            structural = self.tools.run(
                "structural_rules",
                items=items,
                framework_matters=coverage_matters or None,
            )
            all_hits = label_hard_rule_fallback_hits(list(structural))
            model_version = "hard_rule_fallback"
            trace.append(
                {
                    "stage": "audit_agent",
                    "status": "failed",
                    "error": agent_error,
                }
            )
            trace.append(
                {
                    "stage": "hard_rule_fallback",
                    "status": "ok",
                    "hits": len(all_hits),
                    "notice": "结果由硬规则兜底产出，已在摘要中标注【硬规则兜底】",
                    "categories": sorted({h.category for h in all_hits}),
                }
            )
            if coverage_matters:
                cov_hits = sum(1 for h in all_hits if h.channel == "coverage" or "coverage" in (h.strategy or ""))
                trace.append({"stage": "coverage_check", "hits": cov_hits, "via": "fallback"})
            else:
                skipped.append("coverage_check")

        for name in skipped:
            if name in {"kb_evidence", "hard_rule_fallback"}:
                continue
            if any(t.get("stage") == name for t in trace):
                continue
            trace.append({"stage": name, "skipped": True})

        fused = fuse_hits(all_hits)
        for ff in fused:
            if judge_mode == "hard_rule_fallback":
                hint = "本条由硬规则兜底产出（大模型不可用或失败），请人工复核。"
                if hint not in (ff.review_hint or ""):
                    ff.review_hint = ((ff.review_hint or "") + " " + hint).strip()
                if "hard_rule_fallback" not in (ff.channels or []):
                    ff.channels = list(ff.channels or []) + ["hard_rule_fallback"]

        kb_applied = False
        if enable_kb and not isinstance(store, NullKnowledgeStore):
            for ff in fused:
                before_cat = ff.category
                kb_ev = self.tools.run(
                    "kb_evidence",
                    knowledge_store=store,
                    scene_code=scene.code,
                    matter=ff.matter,
                    limit=3,
                )
                if kb_ev:
                    ff.evidence = list(ff.evidence or []) + kb_ev
                    if "kb" not in ff.channels:
                        ff.channels = list(ff.channels) + ["kb"]
                assert ff.category == before_cat
            kb_applied = True
            trace.append({"stage": "kb_evidence", "applied": True})
        if not kb_applied:
            skipped.append("kb_evidence")
            trace.append({"stage": "kb_evidence", "skipped": True})

        esc = self.tools.run("escalate_human", fused_findings=fused)
        trace.append({"stage": "escalate", "escalated": esc.get("escalated", 0)})
        trace.append({"stage": "fuse", "fused": len(fused), "judge_mode": judge_mode})

        self.session.query(Finding).filter_by(audit_review_id=review_id).delete()
        saved: list[Finding] = []
        for ff in fused:
            channels = list(ff.channels or [])
            # 覆盖规则命中优先标 coverage_rule（硬规则兜底下也要能区分）
            if "coverage" in channels or (ff.strategy or "") in {
                "coverage_rule",
                "framework_coverage",
            }:
                source_kind = "coverage_rule"
            elif judge_mode == "hard_rule_fallback" or "hard_rule_fallback" in channels:
                source_kind = "hard_rule_fallback"
            elif (
                "agent" in channels
                or "llm" in channels
                or (ff.strategy or "").startswith("audit_agent")
            ):
                source_kind = "audit_agent"
            else:
                source_kind = "cross_check"
            evidence = list(ff.evidence or [])
            if source_kind == "coverage_rule" and not any(
                isinstance(e, dict) and (e.get("source_ref") or e.get("knowledge_hits"))
                for e in evidence
            ):
                evidence.append(
                    {
                        "source_ref": f"coverage-rule:{ff.matter}",
                        "source_display": f"工作覆盖规则：{ff.matter}",
                        "from_channel": "coverage",
                        "text": ff.summary,
                        "department": "",
                        "role": "",
                    }
                )
            finding = Finding(
                batch_id=None,
                audit_review_id=review_id,
                finding_key=ff.finding_key,
                category=ff.category,
                matter=ff.matter,
                summary=ff.summary,
                departments=ff.departments,
                evidence=evidence,
                strategy=ff.strategy,
                confidence=ff.confidence,
                conflict_type=ff.conflict_type,
                cluster_key=ff.cluster_key,
                llm_suggestion=ff.llm_suggestion,
                severity=ff.severity,
                severity_reason=getattr(ff, "severity_reason", "") or "",
                review_hint=ff.review_hint,
                strategy_trace=ff.strategy_trace,
                channels=channels,
                source_kind=source_kind,
                needs_human=ff.needs_human,
                human_status="pending",
            )
            self.session.add(finding)
            saved.append(finding)

        review.status = "reviewed_machine"
        review.pipeline_trace = trace
        review.skipped_stages = skipped
        review.model_version = model_version
        self.session.add(
            AuditEvent(
                batch_id=None,
                audit_review_id=review_id,
                actor=actor,
                action="review_pipeline_run",
                detail={
                    "item_count": len(items),
                    "finding_count": len(saved),
                    "rules_used": len(rules_used),
                    "skipped_stages": skipped,
                    "judge_mode": judge_mode,
                    "agent_error": agent_error or None,
                },
            )
        )
        self.session.flush()
        return saved
