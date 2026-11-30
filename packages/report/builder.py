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

        lines = [
            f"# 内部审核报告：{batch.name}",
            "",
            "> 仅内部审核使用，不进正式发文附件，不当对外材料。",
            "",
            "## 总览",
            f"- 组织场景：{scene.name if scene else batch.scene_id}",
            f"- 职责条目：{len(items)}",
            f"- 发现问题：{len(findings)}",
            f"- 规则包：{batch.rule_pack_version}",
            f"- {framework_line}",
            "",
            "## 问题清单",
            "",
        ]
        for f in findings:
            lines.append(f"### [{f.category}] {f.matter or f.finding_key}")
            lines.append(f"- 摘要：{f.summary}")
            lines.append(f"- 部门：{', '.join(f.departments or [])}")
            lines.append(f"- 策略：{f.strategy}；把握：{f.confidence}；人审：{f.human_status}")
            if f.evidence:
                lines.append("- 证据：")
                for ev in f.evidence:
                    if "knowledge_hits" in ev:
                        lines.append(f"  - 知识库补充（非裁判）：{ev['knowledge_hits']}")
                    else:
                        lines.append(
                            f"  - {ev.get('department')} | {ev.get('role')} | {ev.get('text', '')[:60]} | {ev.get('source_ref')}"
                        )
            lines.append("")
        return "\n".join(lines)
