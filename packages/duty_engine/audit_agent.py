# -*- coding: utf-8 -*-
"""
职责联审智能体：大模型通过工具查看条目/规则并发出 finding。
硬规则可作为 assist 工具；mock 模式用结构检查模拟回合以便本地评测。
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Callable

from common.adapters import KnowledgeStore, NullKnowledgeStore, NullLlmClient
from common.models import DutyItem, ReviewRule
from duty_engine.general_judge import general_judge
from duty_engine.remote_llm import (
    MockDutyLlmClient,
    OpenAICompatibleDutyClient,
    hard_rule_assist_enabled,
    message_content,
    message_tool_calls,
)
from duty_engine.rules import LEAD_ROLES, StructuralRuleEngine, _CATCHALL_MATTER
from duty_engine.types import StrategyHit
from weknora.logger.llm_logger import log_pipeline_step

ALLOWED_CATEGORIES = {
    "overlap",
    "vague",
    "broken_handoff",
    "hard_to_assign",
    "conflict",
    "omission",
    "coverage",
    "suspended",
}

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_items",
            "description": "列出参审职责条目（可按部门过滤）",
            "parameters": {
                "type": "object",
                "properties": {
                    "department": {"type": "string", "description": "部门名，空则全部"},
                    "offset": {"type": "integer"},
                    "limit": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_rules",
            "description": "列出已启用的审核规则摘要（含覆盖类事项抽样）",
            "parameters": {
                "type": "object",
                "properties": {
                    "check_type": {"type": "string"},
                    "limit": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_hard_rule_assist",
            "description": "调用本地硬规则辅助扫描（仅供参考，不是最终结论）",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kb_search",
            "description": "检索知识库补证据，不改变问题类型",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "emit_finding",
            "description": "登记一条审核问题（可多次调用）",
            "parameters": {
                "type": "object",
                "properties": {
                    "category": {
                        "type": "string",
                        "description": "overlap|vague|broken_handoff|hard_to_assign|conflict|omission|coverage|suspended",
                    },
                    "matter": {"type": "string"},
                    "summary": {"type": "string"},
                    "departments": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "evidence_text": {"type": "string"},
                    "confidence": {"type": "string"},
                },
                "required": ["category", "summary"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish",
            "description": "结束审核并提交已发出的问题",
            "parameters": {
                "type": "object",
                "properties": {"note": {"type": "string"}},
            },
        },
    },
]

SYSTEM_PROMPT = """你是政府部门职责清单交叉联审智能体（普适判定，不依赖某一份样例文档）。
你必须只依据已入库职责条目做判断，不得依赖外部硬规则引擎或标准答案。

问题类型仅限：
- overlap：同一事项标题（可忽略轻微措辞差）下，两家及以上角色为主责/主办
- vague：正文（去掉书名号/书名号事项名后）仍含未点明对象的空泛词，例如：
  「有关工作/有关事项/有关部门/有关社会保险/有关校园/有关文旅/有关市场」
  「相关工作/相关事项/相关服务/相关警务/相关专项」
  「配合做好有关…」「配合做好相关…」
  正面例子（应报）：「必要时对有关社会保险经办事项进行协调」「配合做好就业创业相关服务工作」「必要时协调有关部门处理相关警务保障事项」
  反例（不报）：「有关法规/有关规定/有关制度/有关文件/有关要求/有关工作人员」；以及已写明「由某某局主责、本局配合」的规范协同句
- broken_handoff：职责正文（不是事项标题）里明确出现「申报/呈报/报送」，且相关条目正文未见「审批/批复/把关/审核」
- hard_to_assign：写「共同负责/相关部门负责」等却未点名谁主责
- conflict：同一事项既写本局主责/主办，又写「不得作为主责/不得主办」等禁止主责表述
- omission/coverage：仅当启用了覆盖清单时，清单事项无人写主责才报
- suspended：某事项只有配合/协办，没有任何部门写主责/主办

硬性排除（不要报）：
1. 「由某某局主责、本局配合」的规范协同 → 不报 overlap，也不报 vague
2. 「承担…交办的其他任务」类兜底套话 → 不报 hard_to_assign / suspended
3. 不要编造材料里没有的部门或事项
4. 一方主责、另一方配合（即使配合句重复提到主责部门）→ 绝不是 overlap
5. 仅因事项名带「审批/许可/登记/核发」就推断缺审批流程 → 绝不报 broken_handoff；必须正文真有申报/呈报/报送
6. 普通「负责…日常监督检查/实施行政处罚」等具体表述 → 不报 vague

审查顺序（必须逐项做完，避免漏报）：
1. 按事项名归组，找出多主责（overlap）与主责/不得主责打架（conflict）
2. 逐条扫正文，找模糊空话（vague）与共同负责未分主次（hard_to_assign）
3. 只对正文含申报/呈报/报送的条目，检查有无对应审批表述（broken_handoff）
4. 看是否只有配合没有主责（suspended）
5. 若有覆盖清单再查遗漏

真实问题要报全；没有正文证据的类型不要猜。
"""


def _active_tool_schemas() -> list[dict[str, Any]]:
    if hard_rule_assist_enabled():
        return TOOL_SCHEMAS
    return [
        t
        for t in TOOL_SCHEMAS
        if (t.get("function") or {}).get("name") != "run_hard_rule_assist"
    ]


def _item_row(i: DutyItem) -> dict[str, Any]:
    return {
        "id": i.id,
        "department": i.department_name,
        "matter": i.matter_title,
        "role": i.role,
        "duty_text": i.duty_text,
        "source_ref": i.source_ref,
    }


def _rule_row(r: ReviewRule) -> dict[str, Any]:
    definition = r.definition or {}
    matters = list(definition.get("coverage_matters") or [])[:8]
    return {
        "id": r.id,
        "rule_key": r.rule_key,
        "check_type": r.check_type,
        "name": r.name,
        "coverage_matters_sample": matters,
        "owner_dept_id": r.owner_dept_id,
    }


class DutyAuditAgent:
    def __init__(
        self,
        *,
        items: list[DutyItem],
        rules: list[ReviewRule],
        client: Any,
        structural_engine: StructuralRuleEngine | None = None,
        knowledge_store: KnowledgeStore | None = None,
        scene_code: str = "",
        coverage_matters: list[str] | None = None,
        max_steps: int = 10,
    ):
        self.items = items
        self.rules = rules
        self.client = client
        self.engine = structural_engine or StructuralRuleEngine()
        self.knowledge_store = knowledge_store or NullKnowledgeStore()
        self.scene_code = scene_code
        self.coverage_matters = list(coverage_matters or [])
        self.max_steps = max_steps
        self.emitted: list[StrategyHit] = []
        self.tool_trace: list[dict[str, Any]] = []
        self._finished = False

    def run(self) -> tuple[list[StrategyHit], dict[str, Any]]:
        log_pipeline_step(
            "audit_agent.start",
            input_data={
                "item_count": len(self.items),
                "rule_count": len(self.rules),
                "coverage_matter_count": len(self.coverage_matters),
                "scene_code": self.scene_code,
                "client": getattr(self.client, "model_version", type(self.client).__name__),
                "max_steps": self.max_steps,
            },
        )
        if isinstance(self.client, NullLlmClient):
            log_pipeline_step("audit_agent.abort", error="无可用大模型客户端")
            raise RuntimeError("无可用大模型客户端")
        if isinstance(self.client, MockDutyLlmClient) or getattr(
            self.client, "model_version", ""
        ).startswith("mock:"):
            return self._run_mock()
        if not isinstance(self.client, OpenAICompatibleDutyClient):
            # 启发式等无 chat 的客户端
            log_pipeline_step(
                "audit_agent.abort",
                error="当前客户端不支持 chat/tools 智能体联审",
                extra={"client_type": type(self.client).__name__},
            )
            raise RuntimeError("当前客户端不支持 chat/tools 智能体联审")
        mode = (os.getenv("DUTY_AUDIT_JUDGE_MODE") or "oneshot").strip().lower()
        log_pipeline_step("audit_agent.mode", output_data={"judge_mode": mode})
        if mode == "react":
            return self._run_react()
        # 默认 oneshot：一次大模型分析出 JSON，不把任何标准答案塞进提示
        return self._run_oneshot()

    def _items_payload(self) -> list[dict[str, Any]]:
        return [_item_row(i) for i in self.items]

    def _parse_findings_json(self, raw: str) -> list[dict[str, Any]]:
        text = (raw or "").strip()
        fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
        if fence:
            text = fence.group(1).strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            m = re.search(r"\[[\s\S]*\]", text)
            if not m:
                return []
            try:
                data = json.loads(m.group(0))
            except json.JSONDecodeError:
                return []
        if isinstance(data, dict) and isinstance(data.get("findings"), list):
            data = data["findings"]
        if not isinstance(data, list):
            return []
        rows: list[dict[str, Any]] = []
        for x in data:
            if not isinstance(x, dict):
                continue
            # 兼容模型偶发用 type 代替 category
            if not x.get("category") and x.get("type"):
                x = {**x, "category": x.get("type")}
            if not x.get("summary"):
                cat = str(x.get("category") or "").strip()
                matter = str(x.get("matter") or "").strip()
                deps = "、".join(str(d) for d in (x.get("departments") or []) if d)
                if cat or matter:
                    x = {
                        **x,
                        "summary": f"{cat or '问题'}：{matter or '未标注事项'}"
                        + (f"（{deps}）" if deps else ""),
                    }
            if not x.get("evidence_text"):
                x = {
                    **x,
                    "evidence_text": str(x.get("summary") or x.get("matter") or ""),
                }
            rows.append(x)
        return rows

    def _run_oneshot(self) -> tuple[list[StrategyHit], dict[str, Any]]:
        """大模型一次读完全部条目并输出 finding JSON（提示中不含标准答案）。"""
        ask = (
            "请按系统提示的审查顺序，完整审查以上职责条目并找出全部问题。"
            "只输出 JSON 数组，每项字段："
            "category, matter, summary, departments(数组), evidence_text, confidence。"
            "category 仅限 overlap/vague/broken_handoff/hard_to_assign/conflict/"
            "omission/coverage/suspended。无问题则输出 []。"
            "要求：同类问题若有多处，全部列出，不要只报一条；"
            "evidence_text 请摘录条目原文关键句；"
            "overlap 仅当同一事项有两家及以上角色为主责/主办；"
            "一方主责、另一方配合绝不是 overlap；"
            "broken_handoff 仅当正文出现申报/呈报/报送且缺审批类表述，"
            "不要仅因事项名含审批/许可/登记就报衔接断裂。"
        )
        user_payload = {
            "duty_items": self._items_payload(),
            "enabled_rule_types": sorted({r.check_type for r in self.rules}),
            "coverage_matter_count": len(self.coverage_matters),
            "coverage_matters_sample": list(self.coverage_matters or [])[:20],
            "ask": ask,
        }
        messages = [
            {
                "role": "system",
                "content": SYSTEM_PROMPT
                + "\n本模式不提供硬规则辅助，请独立审查。"
                + "\n只输出 JSON 数组，不要解释。",
            },
            {
                "role": "user",
                "content": json.dumps(user_payload, ensure_ascii=False),
            },
        ]
        log_pipeline_step(
            "audit_agent.oneshot.request",
            input_data={
                "message_roles": [m.get("role") for m in messages],
                "duty_item_count": len(user_payload["duty_items"]),
                "enabled_rule_types": user_payload["enabled_rule_types"],
                "hard_rule_assist": hard_rule_assist_enabled(),
                "user_payload_preview": json.dumps(user_payload, ensure_ascii=False)[:4000],
            },
        )
        resp = self.client.chat(
            messages,
            temperature=0.1,
            max_tokens=8192,
            purpose="audit_agent_oneshot",
        )
        raw = message_content(resp)
        rows = self._parse_findings_json(raw)
        log_pipeline_step(
            "audit_agent.oneshot.response_parsed",
            input_data={"raw_content": raw},
            output_data={"parsed_findings": rows, "count": len(rows)},
        )
        self.tool_trace.append({"tool": "oneshot_llm_judge", "raw_findings": len(rows)})
        for row in rows:
            self._emit_from_row(row, strategy="audit_agent_oneshot")
        recall_added = self._run_oneshot_recall()
        focused_added = self._run_oneshot_focused_gaps()
        filled = 0
        if hard_rule_assist_enabled():
            filled = self._assist_fill_missed_hard_hits()
        log_pipeline_step(
            "audit_agent.oneshot.assist_fill",
            output_data={
                "enabled": hard_rule_assist_enabled(),
                "filled": filled,
                "emitted_so_far": len(self.emitted),
            },
        )
        dropped = self._sanitize_against_items()
        log_pipeline_step(
            "audit_agent.oneshot.sanitize",
            output_data={"dropped": dropped, "kept": len(self.emitted)},
        )
        self._finished = True
        extra_steps = int(recall_added is not None) + int(focused_added is not None)
        meta = {
            "mode": "oneshot",
            "steps": 1 + extra_steps,
            "emitted": len(self.emitted),
            "recall_added": recall_added or 0,
            "focused_added": focused_added or 0,
            "assist_filled": filled,
            "hard_rule_assist": hard_rule_assist_enabled(),
            "dropped": dropped,
            "finished": True,
            "model_version": getattr(self.client, "model_version", "remote"),
            "tool_trace": self.tool_trace,
        }
        log_pipeline_step("audit_agent.oneshot.done", output_data=meta)
        return list(self.emitted), meta

    def _backfill_row_from_items(self, row: dict[str, Any]) -> dict[str, Any]:
        """模型漏写部门/证据时，用条目原文补全（不做新判定）。"""
        out = dict(row)
        matter = str(out.get("matter") or "").strip()
        deps = [str(d) for d in (out.get("departments") or []) if d]
        evidence = str(out.get("evidence_text") or "").strip()
        matched = []
        for i in self.items:
            title = (i.matter_title or "").strip()
            text = i.duty_text or ""
            if matter and not (
                title == matter or matter in title or title in matter or matter in text
            ):
                continue
            if not matter and deps and i.department_name not in deps:
                continue
            matched.append(i)
        if not deps and matched:
            # overlap：补全部主责部门；其他：补匹配到的部门
            cat = str(out.get("category") or "")
            if cat == "overlap":
                deps = sorted(
                    {
                        i.department_name
                        for i in self.items
                        if i.role in LEAD_ROLES
                        and (
                            (i.matter_title or "").strip() == matter
                            or matter in (i.matter_title or "")
                            or (i.matter_title or "") in matter
                        )
                    }
                )
            else:
                deps = sorted({i.department_name for i in matched if i.department_name})
        if matched:
            texts = "；".join(
                (i.duty_text or "").strip() for i in matched[:4] if (i.duty_text or "").strip()
            )
            if texts:
                if not evidence:
                    evidence = texts
                elif texts not in evidence:
                    evidence = f"{evidence}；{texts}"
        if deps:
            out["departments"] = deps
        if evidence:
            out["evidence_text"] = evidence
            # 摘要过短或只是类型标签时，用原文增强，便于对照与人工阅读
            summary = str(out.get("summary") or "").strip()
            if (not summary) or summary.startswith(("overlap", "vague", "conflict", "broken_handoff", "hard_to_assign", "问题")):
                cat = str(out.get("category") or "").strip() or "问题"
                out["summary"] = f"{cat}：{matter or '未标注事项'}" + (
                    f"（{'、'.join(deps)}）" if deps else ""
                )
                if texts := "；".join(
                    (i.duty_text or "").strip() for i in matched[:2] if (i.duty_text or "").strip()
                ):
                    out["summary"] = f"{out['summary']}。依据：{texts}"
        return out

    def _emit_from_row(self, row: dict[str, Any], *, strategy: str) -> None:
        row = self._backfill_row_from_items(row)
        self._emit(
            category=str(row.get("category") or ""),
            matter=str(row.get("matter") or ""),
            summary=str(row.get("summary") or ""),
            departments=list(row.get("departments") or []),
            evidence_text=str(row.get("evidence_text") or row.get("summary") or ""),
            confidence=str(row.get("confidence") or "medium"),
            strategy=strategy,
        )

    def _build_recall_candidates(self) -> dict[str, Any]:
        """
        只做线索抽样，不做结论：把容易漏看的原文片段再递给模型复核。
        """
        lead_groups: dict[str, list[dict[str, str]]] = {}
        for i in self.items:
            if i.role not in LEAD_ROLES:
                continue
            matter = (i.matter_title or "").strip()
            if not matter:
                continue
            lead_groups.setdefault(matter, []).append(
                {
                    "department": i.department_name,
                    "role": i.role or "",
                    "duty_text": i.duty_text or "",
                }
            )
        multi_lead = [
            {"matter": m, "leads": rows}
            for m, rows in lead_groups.items()
            if len({r["department"] for r in rows}) >= 2
        ]

        vague_re = re.compile(
            r"(有关(?!法规|规定|制度|文件|要求|工作人员)|相关(?!法规|规定|制度|文件|要求)|配合做好有关|共同负责|相关部门)"
        )
        ban_re = re.compile(r"不得作为|不得由本局作为主责|本局不得作为主责|不得作为主责")
        up_re = re.compile(r"申报|呈报|报送")
        vague_lines: list[dict[str, str]] = []
        ban_lines: list[dict[str, str]] = []
        up_lines: list[dict[str, str]] = []
        for i in self.items:
            text = i.duty_text or ""
            title = i.matter_title or ""
            # 书名号内的法规名不算空话线索
            probe = re.sub(r"「[^」]*」", "", text)
            probe = re.sub(r"《[^》]*》", "", probe)
            row = {
                "department": i.department_name,
                "matter": title,
                "role": i.role or "",
                "duty_text": text,
            }
            if vague_re.search(probe):
                vague_lines.append(row)
            if ban_re.search(text) or (i.role or "") == "不得主责":
                ban_lines.append(row)
            if up_re.search(text):
                up_lines.append(row)

        already = [
            {
                "category": h.category,
                "matter": h.matter,
                "departments": list(h.departments or []),
            }
            for h in self.emitted
        ]
        return {
            "multi_lead_same_matter": multi_lead[:30],
            "possible_vague_lines": vague_lines[:40],
            "possible_ban_lead_lines": ban_lines[:30],
            "possible_upstream_lines": up_lines[:30],
            "already_reported": already,
        }

    def _run_oneshot_recall(self) -> int | None:
        """第二轮：把候选线索交给大模型查漏，仍由模型判定。"""
        candidates = self._build_recall_candidates()
        if not (
            candidates["multi_lead_same_matter"]
            or candidates["possible_vague_lines"]
            or candidates["possible_ban_lead_lines"]
            or candidates["possible_upstream_lines"]
        ):
            log_pipeline_step(
                "audit_agent.oneshot.recall_skip",
                output_data={"reason": "no_candidates"},
            )
            return None
        payload = {
            "candidates": candidates,
            "ask": (
                "这是查漏复核。候选是原文线索；已在 already_reported 的不要重复。"
                "判定规则："
                "1) multi_lead_same_matter：同一事项两家及以上主责/主办 → 必须报 overlap；"
                "2) possible_vague_lines：若正文去掉书名号后仍含「有关…/相关…/配合做好有关|相关」且不是法规/规定/制度/文件/要求，"
                "则必须报 vague（不要因为句子短或带「必要时」就放过）；"
                "3) possible_ban_lead_lines：同事项另有主责 → 报 conflict；"
                "4) possible_upstream_lines：正文有申报/呈报/报送且缺审批/批复/把关/审核 → 报 broken_handoff。"
                "只输出补充 JSON 数组；确实都不必报才输出 []。"
            ),
        }
        messages = [
            {
                "role": "system",
                "content": SYSTEM_PROMPT
                + "\n本轮是查漏复核，只输出 JSON 数组，不要解释。",
            },
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        log_pipeline_step(
            "audit_agent.oneshot.recall_request",
            input_data={
                "multi_lead": len(candidates["multi_lead_same_matter"]),
                "vague_lines": len(candidates["possible_vague_lines"]),
                "ban_lines": len(candidates["possible_ban_lead_lines"]),
                "upstream_lines": len(candidates["possible_upstream_lines"]),
                "already": len(candidates["already_reported"]),
                "payload_preview": json.dumps(payload, ensure_ascii=False)[:4000],
            },
        )
        resp = self.client.chat(
            messages,
            temperature=0.0,
            max_tokens=4096,
            purpose="audit_agent_oneshot_recall",
        )
        raw = message_content(resp)
        rows = self._parse_findings_json(raw)
        before = len(self.emitted)
        existing = {
            (h.category, (h.matter or "").strip(), tuple(sorted(h.departments or [])))
            for h in self.emitted
        }
        added = 0
        for row in rows:
            cat = str(row.get("category") or "").strip()
            matter = str(row.get("matter") or "").strip()
            deps = tuple(sorted(str(d) for d in (row.get("departments") or []) if d))
            key = (cat if cat != "coverage" else "omission", matter, deps)
            # coverage 存成 omission，这里近似去重
            approx = (cat, matter, deps)
            if approx in existing or key in existing:
                continue
            self._emit_from_row(row, strategy="audit_agent_oneshot_recall")
            existing.add(approx)
            added += 1
        log_pipeline_step(
            "audit_agent.oneshot.recall_parsed",
            input_data={"raw_content": raw},
            output_data={"parsed": len(rows), "added": added, "emitted_before": before},
        )
        self.tool_trace.append(
            {"tool": "oneshot_llm_recall", "raw_findings": len(rows), "added": added}
        )
        return added

    def _has_finding(self, category: str, matter: str = "") -> bool:
        matter = (matter or "").strip()
        for h in self.emitted:
            if h.category != category and not (
                category == "coverage" and h.category == "omission"
            ):
                continue
            if not matter:
                return True
            hm = (h.matter or "").strip()
            if hm == matter or matter in hm or hm in matter:
                return True
        return False

    def _merge_llm_rows(self, rows: list[dict[str, Any]], *, strategy: str) -> int:
        existing = {
            (h.category, (h.matter or "").strip(), tuple(sorted(h.departments or [])))
            for h in self.emitted
        }
        added = 0
        for row in rows:
            cat = str(row.get("category") or "").strip()
            matter = str(row.get("matter") or "").strip()
            deps = tuple(sorted(str(d) for d in (row.get("departments") or []) if d))
            approx = (cat, matter, deps)
            if approx in existing:
                continue
            before = len(self.emitted)
            self._emit_from_row(row, strategy=strategy)
            if len(self.emitted) == before:
                continue
            existing.add(
                (
                    self.emitted[-1].category,
                    (self.emitted[-1].matter or "").strip(),
                    tuple(sorted(self.emitted[-1].departments or [])),
                )
            )
            added += 1
        return added

    def _ask_json_findings(self, *, purpose: str, system: str, user_obj: dict[str, Any]) -> list[dict[str, Any]]:
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(user_obj, ensure_ascii=False)},
        ]
        log_pipeline_step(
            f"audit_agent.oneshot.{purpose}.request",
            input_data={"payload_preview": json.dumps(user_obj, ensure_ascii=False)[:4000]},
        )
        resp = self.client.chat(
            messages,
            temperature=0.0,
            max_tokens=4096,
            purpose=f"audit_agent_{purpose}",
        )
        raw = message_content(resp)
        rows = self._parse_findings_json(raw)
        log_pipeline_step(
            f"audit_agent.oneshot.{purpose}.parsed",
            input_data={"raw_content": raw},
            output_data={"count": len(rows)},
        )
        return rows

    def _run_oneshot_focused_gaps(self) -> int | None:
        """
        针对首轮+查漏仍可能漏掉的两类稳定题型，再做专题提问（仍由大模型判定）。
        """
        candidates = self._build_recall_candidates()
        added_total = 0
        did = False

        pending_overlap = [
            g
            for g in candidates["multi_lead_same_matter"]
            if not self._has_finding("overlap", g.get("matter") or "")
        ]
        if pending_overlap:
            did = True
            rows = self._ask_json_findings(
                purpose="focused_overlap",
                system=(
                    SYSTEM_PROMPT
                    + "\n现在只判断 overlap。"
                    + "只要同一事项下两家及以上部门角色为主责/主办，就必须输出 overlap finding。"
                    + "只输出 JSON 数组。"
                ),
                user_obj={
                    "groups": pending_overlap,
                    "ask": "以下每组都是同事项多部门主责原文。请全部报 overlap，不要输出空数组。",
                },
            )
            added_total += self._merge_llm_rows(rows, strategy="audit_agent_focused_overlap")

        if candidates["possible_vague_lines"] and not self._has_finding("vague"):
            did = True
            rows = self._ask_json_findings(
                purpose="focused_vague",
                system=(
                    SYSTEM_PROMPT
                    + "\n现在只判断 vague。"
                    + "下面每条都是已检出含「有关/相关」的原文；除非属于法规/规定/制度/文件/要求，否则应报 vague。"
                    + "只输出 JSON 数组。"
                ),
                user_obj={
                    "lines": candidates["possible_vague_lines"],
                    "ask": (
                        "请对每条给出 vague finding（可多条）。"
                        "evidence_text 必须摘录原文。"
                        "不要因为「必要时」「协调」「配合」就认为不算空泛。"
                    ),
                },
            )
            added_total += self._merge_llm_rows(rows, strategy="audit_agent_focused_vague")

        if not did:
            return None
        self.tool_trace.append({"tool": "oneshot_llm_focused", "added": added_total})
        return added_total

    def _assist_fill_missed_hard_hits(self) -> int:
        """
        可选：大模型主判后用结构检查补漏（默认关闭）。
        覆盖：overlap / conflict / broken_handoff / hard_to_assign / vague / suspended。
        """
        if not hard_rule_assist_enabled():
            return 0
        assists = general_judge(
            self.items,
            coverage_matters=self.coverage_matters or None,
        )
        existing = {
            (h.category, (h.matter or "").strip(), tuple(sorted(h.departments or [])))
            for h in self.emitted
        }
        filled = 0
        allow = {
            "overlap",
            "conflict",
            "broken_handoff",
            "hard_to_assign",
            "vague",
            "suspended",
        }
        for rf in assists:
            cat = rf.category
            if cat == "omission" and (rf.strategy or "") in {"coverage_rule", "framework_coverage"}:
                continue
            if cat == "omission":
                continue
            if cat not in allow:
                continue
            key = (cat, (rf.matter or "").strip(), tuple(sorted(rf.departments or [])))
            if key in existing:
                continue
            # 同事项同类已由模型报过（部门集合不同也算已覆盖）则跳过模糊叠报
            if cat == "vague" and any(
                h.category == "vague"
                and (h.matter or "").strip() == (rf.matter or "").strip()
                for h in self.emitted
            ):
                continue
            self._emit(
                category=cat,
                matter=rf.matter,
                summary=rf.summary,
                departments=list(rf.departments or []),
                evidence_text=(rf.evidence[0].get("text") if rf.evidence else "") or "",
                confidence=rf.confidence or "high",
                strategy="audit_agent_assist_fill",
            )
            existing.add(key)
            filled += 1
        if filled:
            self.tool_trace.append({"tool": "assist_fill", "filled": filled})
        return filled

    def _run_mock(self) -> tuple[list[StrategyHit], dict[str, Any]]:
        """用硬规则结果模拟智能体 emit，走同一落库通道（channel=llm）。"""
        log_pipeline_step(
            "audit_agent.mock.start",
            input_data={"items": len(self.items), "rules": len(self.rules)},
        )
        self.tool_trace.append({"tool": "list_items", "count": len(self.items)})
        self.tool_trace.append({"tool": "list_rules", "count": len(self.rules)})
        assists = general_judge(
            self.items,
            coverage_matters=self.coverage_matters or None,
        )
        log_pipeline_step(
            "audit_agent.mock.hard_assist",
            output_data={
                "hits": [
                    {
                        "category": f.category,
                        "matter": f.matter,
                        "summary": f.summary,
                        "departments": f.departments,
                    }
                    for f in assists[:40]
                ],
                "count": len(assists),
            },
        )
        self.tool_trace.append({"tool": "run_hard_rule_assist", "hits": len(assists)})
        for rf in assists:
            cat = "coverage" if rf.category == "omission" and "coverage" in (
                rf.strategy or ""
            ) else rf.category
            if cat == "omission" and (rf.strategy or "") == "coverage_rule":
                cat = "coverage"
            self._emit(
                category=cat if cat in ALLOWED_CATEGORIES else rf.category,
                matter=rf.matter,
                summary=rf.summary,
                departments=list(rf.departments or []),
                evidence_text=(rf.evidence[0].get("text") if rf.evidence else "") or "",
                confidence=rf.confidence or "medium",
                strategy="audit_agent_mock",
            )
        self.tool_trace.append({"tool": "finish", "note": "mock"})
        dropped = self._sanitize_against_items()
        meta = {
            "mode": "mock",
            "steps": len(self.tool_trace),
            "emitted": len(self.emitted),
            "dropped": dropped,
            "model_version": getattr(self.client, "model_version", "mock"),
        }
        log_pipeline_step("audit_agent.mock.done", output_data=meta)
        return list(self.emitted), meta

    def _run_react(self) -> tuple[list[StrategyHit], dict[str, Any]]:
        system = SYSTEM_PROMPT
        if not hard_rule_assist_enabled():
            system += "\n本模式未开放硬规则辅助工具，请只依据条目自行判断并发出 finding。"
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": (
                    f"共有 {len(self.items)} 条职责条目、{len(self.rules)} 条已启用规则"
                    f"（覆盖事项约 {len(self.coverage_matters)}）。请开始联审。"
                ),
            },
        ]
        tools = _active_tool_schemas()
        log_pipeline_step(
            "audit_agent.react.start",
            input_data={
                "initial_user": messages[1]["content"],
                "max_steps": self.max_steps,
                "hard_rule_assist": hard_rule_assist_enabled(),
                "tool_names": [(t.get("function") or {}).get("name") for t in tools],
            },
        )
        steps = 0
        while steps < self.max_steps and not self._finished:
            steps += 1
            log_pipeline_step(
                f"audit_agent.react.step_{steps}.request",
                input_data={
                    "message_count": len(messages),
                    "messages": messages,
                },
            )
            resp = self.client.chat(
                messages,
                tools=tools,
                temperature=0.1,
                purpose=f"audit_agent_react_step_{steps}",
            )
            msg = ((resp.get("choices") or [{}])[0].get("message") or {})
            messages.append(
                {
                    "role": "assistant",
                    "content": msg.get("content"),
                    "tool_calls": msg.get("tool_calls"),
                }
            )
            calls = message_tool_calls(resp)
            log_pipeline_step(
                f"audit_agent.react.step_{steps}.model_output",
                output_data={
                    "content": msg.get("content"),
                    "tool_calls": calls,
                },
            )
            if not calls:
                # 无 tool_calls：尝试从正文解析 finish
                content = message_content(resp)
                if "finish" in (content or "").lower():
                    self._finished = True
                    self.tool_trace.append({"tool": "finish", "note": "text"})
                    log_pipeline_step(
                        f"audit_agent.react.step_{steps}.finish_by_text",
                        output_data={"content": content},
                    )
                    break
                # 提醒必须用工具
                remind = "请通过工具 emit_finding 登记问题，完成后调用 finish。"
                messages.append({"role": "user", "content": remind})
                log_pipeline_step(
                    f"audit_agent.react.step_{steps}.remind_tools",
                    output_data={"remind": remind},
                )
                continue
            for call in calls:
                result = self._dispatch(call["name"], call.get("arguments") or {})
                log_pipeline_step(
                    f"audit_agent.react.step_{steps}.tool.{call['name']}",
                    input_data={"arguments": call.get("arguments")},
                    output_data=result,
                )
                self.tool_trace.append(
                    {"tool": call["name"], "arguments": call.get("arguments"), "ok": True}
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id") or call["name"],
                        "content": json.dumps(result, ensure_ascii=False)[:6000],
                    }
                )
                if self._finished:
                    break
        dropped = self._sanitize_against_items()
        meta = {
            "mode": "agent",
            "steps": steps,
            "emitted": len(self.emitted),
            "dropped": dropped,
            "finished": self._finished,
            "model_version": getattr(self.client, "model_version", "remote"),
            "tool_trace": self.tool_trace[-30:],
        }
        log_pipeline_step("audit_agent.react.done", output_data=meta)
        if not self.emitted and not self._finished:
            log_pipeline_step(
                "audit_agent.react.abort",
                error="智能体未产出 finding 且未正常 finish",
                extra=meta,
            )
            raise RuntimeError("智能体未产出 finding 且未正常 finish")
        return list(self.emitted), meta

    def _lead_depts_for_matter(self, matter: str) -> set[str]:
        matter = (matter or "").strip()
        if not matter:
            return set()
        leads: set[str] = set()
        for i in self.items:
            title = (i.matter_title or "").strip()
            if title != matter and matter not in title and title not in matter:
                continue
            if i.role in LEAD_ROLES:
                leads.add(i.department_name)
        return leads

    def _sanitize_against_items(self) -> int:
        """
        用条目事实校验模型产出（不是硬规则找问题，只挡明显胡说）：
        - overlap 必须对应 >=2 家主责/主办
        - vague 不打在「他局主责、本局配合」规范协同句上
        - hard_to_assign 不打交办其他任务套话
        - broken_handoff 必须能在职责正文看到申报/呈报/报送
        """
        up_mark = re.compile(r"申报|呈报|报送")
        kept: list[StrategyHit] = []
        dropped = 0
        for hit in self.emitted:
            cat = hit.category
            matter = hit.matter or ""
            blob = hit.summary + "\n" + "\n".join(
                str((e or {}).get("text") or "") for e in (hit.evidence or []) if isinstance(e, dict)
            )
            if cat == "overlap":
                leads = self._lead_depts_for_matter(matter)
                if len(leads) < 2:
                    dropped += 1
                    self.tool_trace.append(
                        {
                            "tool": "sanitize_drop",
                            "reason": "overlap_needs_two_leads",
                            "matter": matter,
                            "leads": sorted(leads),
                        }
                    )
                    continue
            if cat == "broken_handoff":
                has_up = False
                for i in self.items:
                    text = i.duty_text or ""
                    if not up_mark.search(text):
                        continue
                    title = i.matter_title or ""
                    if (
                        matter
                        and (matter in title or title in matter or matter in text or title in blob)
                    ) or up_mark.search(blob):
                        has_up = True
                        break
                if not has_up and not up_mark.search(blob):
                    dropped += 1
                    self.tool_trace.append(
                        {
                            "tool": "sanitize_drop",
                            "reason": "broken_handoff_needs_upstream_text",
                            "matter": matter,
                        }
                    )
                    continue
            if cat == "vague":
                # 若命中部门的对应条目是规范配合句，则丢掉
                drop_vague = False
                for i in self.items:
                    if i.department_name not in (hit.departments or []):
                        continue
                    text = i.duty_text or ""
                    if StructuralRuleEngine._is_named_support(text):
                        # 证据也指向该句
                        if (i.matter_title or "") in matter or (i.matter_title or "") in blob or text[:20] in blob:
                            drop_vague = True
                            break
                        if not matter and i.department_name in (hit.departments or []):
                            # 部门级 vague：若该部门仅有规范配合句触发，需更严
                            pass
                if drop_vague:
                    dropped += 1
                    self.tool_trace.append(
                        {"tool": "sanitize_drop", "reason": "vague_named_support", "matter": matter}
                    )
                    continue
            if cat == "hard_to_assign":
                if _CATCHALL_MATTER.search(matter) or _CATCHALL_MATTER.search(blob):
                    dropped += 1
                    self.tool_trace.append(
                        {"tool": "sanitize_drop", "reason": "catchall_task", "matter": matter}
                    )
                    continue
            kept.append(hit)
        self.emitted = kept
        return dropped

    def _dispatch(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        log_pipeline_step(
            f"audit_agent.tool.dispatch.{name}",
            input_data={"arguments": args},
        )
        if name == "list_items":
            dept = (args.get("department") or "").strip()
            offset = int(args.get("offset") or 0)
            limit = min(int(args.get("limit") or 40), 80)
            rows = [_item_row(i) for i in self.items]
            if dept:
                rows = [r for r in rows if r["department"] == dept]
            out = {"total": len(rows), "items": rows[offset : offset + limit]}
            log_pipeline_step(f"audit_agent.tool.result.{name}", output_data={"total": out["total"]})
            return out
        if name == "list_rules":
            check_type = (args.get("check_type") or "").strip()
            limit = min(int(args.get("limit") or 40), 80)
            rows = [_rule_row(r) for r in self.rules]
            if check_type:
                rows = [r for r in rows if r["check_type"] == check_type]
            # 覆盖类很多时只抽样
            out = {"total": len(rows), "rules": rows[:limit]}
            log_pipeline_step(f"audit_agent.tool.result.{name}", output_data={"total": out["total"]})
            return out
        if name == "run_hard_rule_assist":
            if not hard_rule_assist_enabled():
                out = {
                    "assist_only": True,
                    "disabled": True,
                    "hits": [],
                    "message": "硬规则辅助已关闭，请仅依据职责条目自行判断",
                }
                log_pipeline_step(
                    f"audit_agent.tool.result.{name}",
                    output_data={"disabled": True, "hit_count": 0},
                )
                return out
            findings = general_judge(
                self.items,
                coverage_matters=self.coverage_matters or None,
            )
            out = {
                "assist_only": True,
                "hits": [
                    {
                        "category": f.category,
                        "matter": f.matter,
                        "summary": f.summary,
                        "departments": f.departments,
                    }
                    for f in findings[:40]
                ],
            }
            log_pipeline_step(
                f"audit_agent.tool.result.{name}",
                output_data={"hit_count": len(out["hits"])},
            )
            return out
        if name == "kb_search":
            q = str(args.get("query") or "")
            limit = int(args.get("limit") or 3)
            hits = self.knowledge_store.search(self.scene_code, q, limit=limit) or []
            out = {"hits": hits}
            log_pipeline_step(
                f"audit_agent.tool.result.{name}",
                input_data={"query": q},
                output_data={"hit_count": len(hits)},
            )
            return out
        if name == "emit_finding":
            self._emit(
                category=str(args.get("category") or ""),
                matter=str(args.get("matter") or ""),
                summary=str(args.get("summary") or ""),
                departments=list(args.get("departments") or []),
                evidence_text=str(args.get("evidence_text") or ""),
                confidence=str(args.get("confidence") or "medium"),
                strategy="audit_agent",
            )
            out = {"accepted": True, "count": len(self.emitted)}
            log_pipeline_step(f"audit_agent.tool.result.{name}", output_data=out)
            return out
        if name == "finish":
            self._finished = True
            out = {"ok": True, "emitted": len(self.emitted), "note": args.get("note")}
            log_pipeline_step(f"audit_agent.tool.result.{name}", output_data=out)
            return out
        err = {"error": f"unknown tool: {name}"}
        log_pipeline_step(f"audit_agent.tool.result.{name}", error=err["error"])
        return err

    def _emit(
        self,
        *,
        category: str,
        matter: str,
        summary: str,
        departments: list[str],
        evidence_text: str,
        confidence: str,
        strategy: str,
    ) -> None:
        cat = (category or "").strip()
        if cat == "coverage":
            # 落库与融合仍用 omission + coverage 通道，便于兼容既有报告
            store_cat = "omission"
            channel = "coverage"
            strategy_name = "coverage_rule"
        else:
            store_cat = cat if cat in ALLOWED_CATEGORIES else "vague"
            channel = "agent"
            strategy_name = strategy
        if not summary:
            return
        key = f"{store_cat}:{matter or summary[:24]}:{len(self.emitted)}"
        evidence = []
        if evidence_text:
            evidence.append(
                {
                    "text": evidence_text,
                    "from_channel": channel,
                    "source_display": "智能体联审",
                }
            )
        self.emitted.append(
            StrategyHit(
                finding_key=key[:64],
                category=store_cat,
                matter=matter or summary[:80],
                summary=summary,
                departments=[d for d in departments if d],
                evidence=evidence,
                channel=channel,
                confidence=confidence or "high",
                strategy=strategy_name,
                score=0.95 if channel == "agent" else 0.8,
            )
        )


def run_audit_agent(
    *,
    items: list[DutyItem],
    rules: list[ReviewRule],
    client: Any,
    structural_engine: StructuralRuleEngine | None = None,
    knowledge_store: KnowledgeStore | None = None,
    scene_code: str = "",
    coverage_matters: list[str] | None = None,
    max_steps: int = 10,
) -> tuple[list[StrategyHit], dict[str, Any]]:
    agent = DutyAuditAgent(
        items=items,
        rules=rules,
        client=client,
        structural_engine=structural_engine,
        knowledge_store=knowledge_store,
        scene_code=scene_code,
        coverage_matters=coverage_matters,
        max_steps=max_steps,
    )
    return agent.run()


def label_hard_rule_fallback_hits(hits: list[StrategyHit]) -> list[StrategyHit]:
    """给硬规则兜底结果打标，便于告知用户。"""
    out: list[StrategyHit] = []
    for h in hits:
        summary = h.summary or ""
        if not summary.startswith("【硬规则兜底】"):
            summary = f"【硬规则兜底】{summary}"
        out.append(
            StrategyHit(
                finding_key=h.finding_key,
                category=h.category,
                matter=h.matter,
                summary=summary,
                departments=list(h.departments or []),
                evidence=list(h.evidence or [])
                + [
                    {
                        "text": "本条由硬规则兜底产出（大模型不可用、超时或失败），请人工复核。",
                        "from_channel": "hard_rule_fallback",
                        "source_display": "硬规则兜底",
                    }
                ],
                channel="structural",
                confidence=h.confidence,
                conflict_type=h.conflict_type,
                cluster_key=h.cluster_key,
                strategy="hard_rule_fallback",
                score=h.score,
            )
        )
    return out
