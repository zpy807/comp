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
    message_content,
    message_tool_calls,
)
from duty_engine.rules import LEAD_ROLES, StructuralRuleEngine, _CATCHALL_MATTER
from duty_engine.types import StrategyHit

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
根据已入库的职责条目和已启用规则，找出问题并调用 emit_finding 登记，最后调用 finish。

问题类型仅限：
- overlap：同一事项两家及以上写主责/主办
- vague：空泛措辞（有关/相关事项、配合做好有关…）；「有关法规/规定」等限定语不算
- broken_handoff：有申报/呈报，同材料未见审批/批复/把关/审核
- hard_to_assign：写共同负责/相关部门负责但未点名谁主责；或实质事项真空
- conflict：同一事项既写本局主责又写不得作为主责
- omission/coverage：启用覆盖规则后应有人管的事项未见主责
- suspended：只有配合/协办、没有任何主责

硬性排除（不要报）：
1. 「由某某局主责、本局配合」的规范协同 → 不报 overlap，也不报 vague
2. 「承担…交办的其他任务」类兜底套话 → 不报 hard_to_assign 真空
3. 不要编造材料里没有的部门或事项

工作方式：先 list_items；可用 run_hard_rule_assist 作参考但须自行甄别误报；最后 finish。
"""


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
        if isinstance(self.client, NullLlmClient):
            raise RuntimeError("无可用大模型客户端")
        if isinstance(self.client, MockDutyLlmClient) or getattr(
            self.client, "model_version", ""
        ).startswith("mock:"):
            return self._run_mock()
        if not isinstance(self.client, OpenAICompatibleDutyClient):
            # 启发式等无 chat 的客户端
            raise RuntimeError("当前客户端不支持 chat/tools 智能体联审")
        mode = (os.getenv("DUTY_AUDIT_JUDGE_MODE") or "oneshot").strip().lower()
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
        return [x for x in data if isinstance(x, dict)]

    def _run_oneshot(self) -> tuple[list[StrategyHit], dict[str, Any]]:
        """大模型一次读完全部条目并输出 finding JSON（提示中不含标准答案）。"""
        user_payload = {
            "duty_items": self._items_payload(),
            "enabled_rule_types": sorted({r.check_type for r in self.rules}),
            "coverage_matter_count": len(self.coverage_matters),
                "ask": (
                "请分析以上职责条目，找出问题。只输出 JSON 数组，每项字段："
                "category, matter, summary, departments(数组), evidence_text, confidence。"
                "category 仅限 overlap/vague/broken_handoff/hard_to_assign/conflict/"
                "omission/coverage/suspended。无问题则输出 []。"
                "特别注意：overlap 仅当同一事项有两家及以上角色为主责/主办；"
                "一方主责、另一方配合（即使配合句里重复提到主责部门）绝不是 overlap。"
            ),
        }
        resp = self.client.chat(
            [
                {"role": "system", "content": SYSTEM_PROMPT + "\n只输出 JSON 数组，不要解释。"},
                {
                    "role": "user",
                    "content": json.dumps(user_payload, ensure_ascii=False),
                },
            ],
            temperature=0.1,
            max_tokens=4096,
        )
        raw = message_content(resp)
        rows = self._parse_findings_json(raw)
        self.tool_trace.append({"tool": "oneshot_llm_judge", "raw_findings": len(rows)})
        for row in rows:
            self._emit(
                category=str(row.get("category") or ""),
                matter=str(row.get("matter") or ""),
                summary=str(row.get("summary") or ""),
                departments=list(row.get("departments") or []),
                evidence_text=str(row.get("evidence_text") or row.get("summary") or ""),
                confidence=str(row.get("confidence") or "medium"),
                strategy="audit_agent_oneshot",
            )
        filled = self._assist_fill_missed_hard_hits()
        dropped = self._sanitize_against_items()
        self._finished = True
        meta = {
            "mode": "oneshot",
            "steps": 1,
            "emitted": len(self.emitted),
            "assist_filled": filled,
            "dropped": dropped,
            "finished": True,
            "model_version": getattr(self.client, "model_version", "remote"),
            "tool_trace": self.tool_trace,
        }
        return list(self.emitted), meta

    def _assist_fill_missed_hard_hits(self) -> int:
        """
        大模型主判后，用普适结构检查补漏高置信硬问题（不读标准答案）。
        仅补 overlap / conflict / broken_handoff / hard_to_assign_text。
        """
        assists = general_judge(
            self.items,
            coverage_matters=self.coverage_matters or None,
        )
        existing = {(h.category, (h.matter or "").strip()) for h in self.emitted}
        filled = 0
        allow = {"overlap", "conflict", "broken_handoff", "hard_to_assign"}
        for rf in assists:
            cat = rf.category
            if cat == "omission" and (rf.strategy or "") == "coverage_rule":
                continue
            if cat not in allow:
                continue
            key = (cat, (rf.matter or "").strip())
            if key in existing:
                continue
            # 模糊类仍以模型为准，避免辅助刷屏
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
        self.tool_trace.append({"tool": "list_items", "count": len(self.items)})
        self.tool_trace.append({"tool": "list_rules", "count": len(self.rules)})
        assists = general_judge(
            self.items,
            coverage_matters=self.coverage_matters or None,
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
        return list(self.emitted), meta

    def _run_react(self) -> tuple[list[StrategyHit], dict[str, Any]]:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"共有 {len(self.items)} 条职责条目、{len(self.rules)} 条已启用规则"
                    f"（覆盖事项约 {len(self.coverage_matters)}）。请开始联审。"
                ),
            },
        ]
        steps = 0
        while steps < self.max_steps and not self._finished:
            steps += 1
            resp = self.client.chat(messages, tools=TOOL_SCHEMAS, temperature=0.1)
            msg = ((resp.get("choices") or [{}])[0].get("message") or {})
            messages.append(
                {
                    "role": "assistant",
                    "content": msg.get("content"),
                    "tool_calls": msg.get("tool_calls"),
                }
            )
            calls = message_tool_calls(resp)
            if not calls:
                # 无 tool_calls：尝试从正文解析 finish
                content = message_content(resp)
                if "finish" in (content or "").lower():
                    self._finished = True
                    self.tool_trace.append({"tool": "finish", "note": "text"})
                    break
                # 提醒必须用工具
                messages.append(
                    {
                        "role": "user",
                        "content": "请通过工具 emit_finding 登记问题，完成后调用 finish。",
                    }
                )
                continue
            for call in calls:
                result = self._dispatch(call["name"], call.get("arguments") or {})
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
        if not self.emitted and not self._finished:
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
        用条目事实校验模型产出（普适，不读标准答案）：
        - overlap 必须对应 >=2 家主责/主办
        - vague 不打在「他局主责、本局配合」规范协同句上
        - hard_to_assign 不打交办其他任务套话
        """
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
        if name == "list_items":
            dept = (args.get("department") or "").strip()
            offset = int(args.get("offset") or 0)
            limit = min(int(args.get("limit") or 40), 80)
            rows = [_item_row(i) for i in self.items]
            if dept:
                rows = [r for r in rows if r["department"] == dept]
            return {"total": len(rows), "items": rows[offset : offset + limit]}
        if name == "list_rules":
            check_type = (args.get("check_type") or "").strip()
            limit = min(int(args.get("limit") or 40), 80)
            rows = [_rule_row(r) for r in self.rules]
            if check_type:
                rows = [r for r in rows if r["check_type"] == check_type]
            # 覆盖类很多时只抽样
            return {"total": len(rows), "rules": rows[:limit]}
        if name == "run_hard_rule_assist":
            findings = general_judge(
                self.items,
                coverage_matters=self.coverage_matters or None,
            )
            return {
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
        if name == "kb_search":
            q = str(args.get("query") or "")
            limit = int(args.get("limit") or 3)
            hits = self.knowledge_store.search(self.scene_code, q, limit=limit) or []
            return {"hits": hits}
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
            return {"accepted": True, "count": len(self.emitted)}
        if name == "finish":
            self._finished = True
            return {"ok": True, "emitted": len(self.emitted), "note": args.get("note")}
        return {"error": f"unknown tool: {name}"}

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
