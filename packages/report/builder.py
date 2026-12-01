from __future__ import annotations

from sqlalchemy.orm import Session

from common.models import AuditBatch, DutyItem, Finding, OrgScene


class ReportBuilder:
    def __init__(self, session: Session):
        self.session = session

    def build_markdown(self, batch_id: int) -> str:
        batch = self.session.get(AuditBatch, batch_id)
        if batch is None:
            raise ValueError(f"batch not found: {batch_id}")
        scene = self.session.get(OrgScene, batch.scene_id)
        items = list(self.session.query(DutyItem).filter_by(batch_id=batch_id).all())
        findings = list(self.session.query(Finding).filter_by(batch_id=batch_id).order_by(Finding.id).all())

        if batch.framework_mounted:
            framework_line = f"已挂载对照框架版本：{batch.framework_version}"
        else:
            framework_line = "未挂载对照框架，仅清单互核"

        red = sum(1 for f in findings if f.severity == "red")
        yellow = sum(1 for f in findings if f.severity == "yellow")
        need_human = sum(1 for f in findings if f.needs_human)
        pending = sum(1 for f in findings if f.human_status == "pending")

        lines = [
            f"# 内部审核报告：{batch.name}",
            "",
            "> 仅内部审核使用，不进正式发文附件，不当对外材料。",
            "> 机器只提问、不定权；人确认后才进内部审核意见。",
            "",
            "## 总览",
            f"- 组织场景：{scene.name if scene else batch.scene_id}",
            f"- 职责条目：{len(items)}",
            f"- 发现问题：{len(findings)}（红 {red} / 黄 {yellow}）",
            f"- 须人审：{need_human}；待处理：{pending}",
            f"- 规则包：{batch.rule_pack_version}",
            f"- 模型位：{batch.model_version or '未启用外网模型'}",
            f"- {framework_line}",
            "",
        ]

        pre = batch.precheck_report or {}
        if pre:
            lines.extend(["## 接入预检", ""])
            lines.append(f"- 预检结论：{'通过' if pre.get('ready') else '未通过'}")
            for issue in pre.get("issues") or []:
                lines.append(f"- 〔{issue.get('level')}〕{issue.get('message')}")
            for tip in pre.get("recommendations") or []:
                lines.append(f"- 建议：{tip}")
            lines.append("")

        trace = batch.pipeline_trace or []
        if trace:
            lines.extend(["## 策略编排轨迹", ""])
            for step in trace:
                lines.append(f"- `{step.get('stage')}`：{ {k: v for k, v in step.items() if k != 'stage'} }")
            lines.append("")

        lines.extend(["## 问题清单（按风险分档）", ""])
        for sev in ("red", "yellow", "green"):
            group = [f for f in findings if (f.severity or "yellow") == sev]
            if not group:
                continue
            label = {"red": "红·优先处理", "yellow": "黄·复核", "green": "绿·可关闭"}[sev]
            lines.append(f"### {label}")
            lines.append("")
            for f in group:
                lines.append(f"#### [{f.category}] {f.matter or f.finding_key}")
                lines.append(f"- 摘要：{f.summary}")
                lines.append(f"- 部门：{', '.join(f.departments or [])}")
                conflict = f"；冲突分型：{f.conflict_type}" if f.conflict_type else ""
                lines.append(
                    f"- 策略通道：{', '.join(f.channels or []) or f.strategy}；"
                    f"把握：{f.confidence}；人审：{f.human_status}{conflict}"
                )
                if f.review_hint:
                    lines.append(f"- 复核建议：{f.review_hint}")
                if f.llm_suggestion:
                    lines.append(f"- 改写/难例说明（不定权）：{f.llm_suggestion}")
                if f.strategy_trace:
                    lines.append("- 策略轨迹：")
                    for st in f.strategy_trace:
                        lines.append(
                            f"  - {st.get('channel')}/{st.get('strategy')} "
                            f"score={st.get('score')} conf={st.get('confidence')}"
                        )
                if f.evidence:
                    lines.append("- 证据：")
                    for ev in f.evidence:
                        if "knowledge_hits" in ev:
                            lines.append(f"  - 知识库补充（非裁判）：{ev['knowledge_hits']}")
                        else:
                            ch = ev.get("from_channel", "")
                            prefix = f"[{ch}] " if ch else ""
                            lines.append(
                                f"  - {prefix}{ev.get('department')} | {ev.get('role')} | "
                                f"{(ev.get('text') or '')[:60]} | {ev.get('source_display') or ev.get('source_ref')}"
                            )
                lines.append("")
        return "\n".join(lines)
