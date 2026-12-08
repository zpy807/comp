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
    coverage_finding_limit,
    hard_rule_assist_enabled,
    message_content,
    message_tool_calls,
)
from duty_engine.rules import LEAD_ROLES, StructuralRuleEngine, _CATCHALL_MATTER
from duty_engine.severity import explain_severity, normalize_severity
from duty_engine.types import StrategyHit
from ragbase.logger.llm_logger import log_pipeline_step


def _case_severity(
    *,
    confidence: str,
    departments: list[str] | None,
    evidence_text: str = "",
) -> str:
    """无大模型显式等级时，按案情估级：看把握与牵涉面，绝不看问题类型。"""
    deps = [d for d in (departments or []) if d]
    conf = (confidence or "").strip().lower()
    if conf == "high" and len(deps) >= 2:
        return "red"
    if conf == "high" and len((evidence_text or "").strip()) >= 40:
        return "red"
    return "yellow"


def _norm_evidence_key(text: str) -> str:
    """去空白与常见前缀，便于证据去重。"""
    t = re.sub(r"\s+", "", (text or "").strip())
    t = re.sub(r"^[「『\[]?[^：:]{0,40}[」』\]]?[：:]", "", t)
    return t


def _split_model_evidence_blob(blob: str) -> list[tuple[str, str]]:
    """
    把模型拼的「部门A：原文；部门B：原文」拆开。
    返回 [(department, quote), ...]；拆不出部门时 department 为空。
    """
    raw = (blob or "").strip()
    if not raw:
        return []
    parts = [p.strip(" ；;。.") for p in re.split(r"[；;]\s*", raw) if p.strip()]
    out: list[tuple[str, str]] = []
    for part in parts:
        m = re.match(r"^([^：:]{2,40})[：:](.+)$", part, flags=re.S)
        if m:
            dept = m.group(1).strip()
            quote = m.group(2).strip().strip("。.")
            if quote:
                out.append((dept, quote))
            continue
        quote = part.strip().strip("。.")
        if quote:
            out.append(("", quote))
    return out


def _format_evidence_line(department: str, text: str) -> str:
    t = (text or "").strip().rstrip("。")
    if not t:
        return ""
    d = (department or "").strip()
    if d:
        return f"{d}：{t}。"
    return f"{t}。"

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
                    "severity": {
                        "type": "string",
                        "description": "风险等级 red|yellow|green，按本条实际影响判定，不要按问题类型套默认值",
                    },
                    "severity_reason": {
                        "type": "string",
                        "description": "一句话说明本条为何定成该档（写清影响，不要只写类型名）",
                    },
                },
                "required": ["category", "summary", "severity"],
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

_NAMED_RELATED_WORK = re.compile(r"负责(?!有关|相关)[^，。；\n]{4,40}?相关工作")
_HOLLOW_VAGUE = re.compile(
    r"有关(?!法规|规定|制度|文件|要求|工作人员)|配合做好|相关事项|相关服务|相关警务|相关专项|相关部门|做好相关工作"
)


def _only_named_related_work(text: str) -> bool:
    """「负责气象灾害防御规划相关工作」：对象已写明，只是用「相关工作」收尾。"""
    if not text or _HOLLOW_VAGUE.search(text):
        return False
    return _NAMED_RELATED_WORK.search(text) is not None


SYSTEM_PROMPT = """你是政府部门职责清单交叉联审智能体（普适判定，不依赖某一份样例文档）。
你必须只依据已入库职责条目做判断，不得依赖外部硬规则引擎或标准答案。
具体报哪些问题、归哪一类，由你根据材料自行判定；不要等待或依赖「问题类型配置页」。

问题类型仅限（内置固定分类，禁止自造类型名）：
- overlap：同一事项标题（可忽略轻微措辞差）下，两家及以上角色为主责/主办
- vague：正文（去掉书名号/书名号事项名后）仍含未点明对象的空泛词，例如：
  「有关工作/有关事项/有关部门/有关社会保险/有关校园/有关文旅/有关市场」
  「相关事项/相关服务/相关警务/相关专项」，以及前面没写具体事项的「相关工作」
  「配合做好有关…」「配合做好相关…」
  正面例子（应报）：「必要时对有关社会保险经办事项进行协调」「配合做好就业创业相关服务工作」「必要时协调有关部门处理相关警务保障事项」「负责有关市场监管相关事项」
  反例（不报）：「有关法规/有关规定/有关制度/有关文件/有关要求/有关工作人员」；已写明「由某某局主责、本局配合」的规范协同句；「负责气象灾害防御规划相关工作」这种对象已经点明、只用「相关工作」收尾的句子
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
7. 「负责」后面已经写明具体事项、只是以「相关工作」收尾，且同句没有「有关 / 配合做好 / 相关事项」→ 不报 vague

审查顺序（必须逐项做完，避免漏报）：
1. 按事项名归组，找出多主责（overlap）与主责/不得主责打架（conflict）
2. 逐条扫正文，找模糊空话（vague）与共同负责未分主次（hard_to_assign）
3. 只对正文含申报/呈报/报送的条目，检查有无对应审批表述（broken_handoff）
4. 看是否只有配合没有主责（suspended）
5. 不要输出 omission/coverage：工作覆盖缺口由系统按启用清单确定性计算，避免抽样漏报或每次数量漂移

真实问题要报全；没有正文证据的类型不要猜。

风险等级（severity）必须按这条问题本身的实际影响判定，禁止按问题类型套默认值：
- red：牵涉面大、易出事难追责、表述直接打架、或多部门主责冲突，应优先处理
- yellow：需要改写或复核，但暂不至于立刻造成重大定责风险
- green：仅作提示、可关闭（一般不要用）
同一类型里既可能是红也可能是黄，请逐条看证据与后果再判。
请同时给出 severity_reason（一句话说明本条为何定成该档，要落到具体影响，不要只重复类型名）。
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
            "category, matter, summary, departments(数组), evidence_text, confidence, severity, severity_reason。"
            "category 仅限 overlap/vague/broken_handoff/hard_to_assign/conflict/suspended。"
            "禁止输出 omission 或 coverage（覆盖缺口由系统按启用清单计算）。无问题则输出 []。"
            "severity 为风险等级 red|yellow|green，必须按本条实际影响逐条判定，"
            "禁止按问题类型套默认严重度（同类问题可以有的红、有的黄）。"
            "severity_reason 用一句话说明本条为何是该档（写清影响，不要只写类型名）。"
            "要求：同类问题若有多处，全部列出，不要只报一条；"
            "evidence_text 请按「部门名：原文短句」摘录，多家用分号分隔，同一句不要重复；"
            "overlap 仅当同一事项有两家及以上角色为主责/主办；"
            "一方主责、另一方配合绝不是 overlap；"
            "broken_handoff 仅当正文出现申报/呈报/报送且缺审批类表述，"
            "不要仅因事项名含审批/许可/登记就报衔接断裂。"
        )
        user_payload = {
            "duty_items": self._items_payload(),
            "enabled_rule_types": sorted({r.check_type for r in self.rules}),
            "coverage_matter_count": len(self.coverage_matters),
            "coverage_note": "覆盖缺口不由本轮模型抽样；系统将按启用清单确定性计算。",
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
            temperature=0.0,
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
            cat = str(row.get("category") or "").strip().lower()
            if cat in {"omission", "coverage"}:
                continue
            self._emit_from_row(row, strategy="audit_agent_oneshot")
        recall_added = self._run_oneshot_recall()
        focused_added = self._run_oneshot_focused_gaps()
        dropped_llm_cov = self._drop_model_coverage_omissions()
        floor_filled = self._apply_structural_floor()
        coverage_meta = self._apply_stable_coverage_gaps()
        filled = 0
        if hard_rule_assist_enabled():
            filled = self._assist_fill_missed_hard_hits()
        log_pipeline_step(
            "audit_agent.oneshot.stabilize",
            output_data={
                "dropped_llm_coverage": dropped_llm_cov,
                "structural_floor": floor_filled,
                "coverage": coverage_meta,
                "assist_enabled": hard_rule_assist_enabled(),
                "assist_filled": filled,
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
            "structural_floor": floor_filled,
            "coverage_gaps_total": coverage_meta.get("total", 0),
            "coverage_emitted": coverage_meta.get("emitted", 0),
            "coverage_mode": coverage_meta.get("mode", "off"),
            "assist_filled": filled,
            "hard_rule_assist": hard_rule_assist_enabled(),
            "dropped": dropped,
            "finished": True,
            "model_version": getattr(self.client, "model_version", "remote"),
            "tool_trace": self.tool_trace,
        }
        log_pipeline_step("audit_agent.oneshot.done", output_data=meta)
        return list(self.emitted), meta

    def _match_items_for_row(
        self, *, matter: str, deps: list[str], category: str = ""
    ) -> list[DutyItem]:
        """按事项名/部门从材料条目里找对应原文。"""
        matched: list[DutyItem] = []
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
        if deps:
            # 优先保留问题点名的部门条目，顺序稳定
            dep_set = set(deps)
            preferred = [i for i in matched if i.department_name in dep_set]
            if preferred:
                matched = preferred + [i for i in matched if i.department_name not in dep_set]
        if not deps and matched and category == "overlap":
            # 重叠类：尽量带上同事项全部主责条目
            leads = [
                i
                for i in self.items
                if i.role in LEAD_ROLES
                and (
                    (i.matter_title or "").strip() == matter
                    or matter in (i.matter_title or "")
                    or (i.matter_title or "") in matter
                )
            ]
            if leads:
                matched = leads
        return matched

    def _build_evidence_entries(
        self,
        *,
        matched: list[DutyItem],
        model_evidence_text: str,
        channel: str,
        departments: list[str],
    ) -> list[dict[str, Any]]:
        """
        证据要给人看懂：一条部门一条原文，去重，不糊成一长串。
        优先用材料条目；模型摘要只在条目对不上时作补充。
        """
        entries: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()

        def add(*, department: str, role: str, text: str, matter: str = "", source_ref: str = "") -> None:
            quote = (text or "").strip().rstrip("。；; ")
            if not quote:
                return
            dept = (department or "").strip()
            key = (dept, _norm_evidence_key(quote))
            if not key[1]:
                return
            # 同句无部门与有部门，保留有部门的
            if not dept:
                for d in departments:
                    alt = (d, key[1])
                    if alt in seen:
                        return
            else:
                bare = ("", key[1])
                if bare in seen:
                    seen.discard(bare)
                    entries[:] = [
                        e
                        for e in entries
                        if not (
                            not (e.get("department") or "").strip()
                            and _norm_evidence_key(str(e.get("text") or "")) == key[1]
                        )
                    ]
            if key in seen:
                return
            seen.add(key)
            entries.append(
                {
                    "department": dept,
                    "role": (role or "").strip(),
                    "matter": (matter or "").strip(),
                    "text": quote,
                    "source_ref": source_ref or "",
                    "from_channel": channel,
                    "source_display": "材料原文",
                }
            )

        for i in matched[:8]:
            add(
                department=i.department_name or "",
                role=i.role or "",
                text=i.duty_text or "",
                matter=i.matter_title or "",
                source_ref=i.source_ref or "",
            )

        if not entries:
            for dept, quote in _split_model_evidence_blob(model_evidence_text):
                add(department=dept, role="", text=quote)

        return entries

    def _backfill_row_from_items(self, row: dict[str, Any]) -> dict[str, Any]:
        """模型漏写部门/证据时，用条目原文补全（不做新判定）。"""
        out = dict(row)
        matter = str(out.get("matter") or "").strip()
        deps = [str(d) for d in (out.get("departments") or []) if d]
        model_evidence = str(out.get("evidence_text") or "").strip()
        cat = str(out.get("category") or "")
        matched = self._match_items_for_row(matter=matter, deps=deps, category=cat)
        if not deps and matched:
            if cat == "overlap":
                deps = sorted(
                    {
                        i.department_name
                        for i in matched
                        if i.role in LEAD_ROLES and i.department_name
                    }
                )
            else:
                deps = sorted({i.department_name for i in matched if i.department_name})
        if deps:
            out["departments"] = deps

        channel = "coverage" if cat == "coverage" else "agent"
        evidence_entries = self._build_evidence_entries(
            matched=matched,
            model_evidence_text=model_evidence,
            channel=channel,
            departments=deps,
        )
        out["_evidence_entries"] = evidence_entries
        # 给严重度/旧字段用的扁平文本：按部门分行，不再无脑拼接重复句
        flat = "；".join(
            _format_evidence_line(str(e.get("department") or ""), str(e.get("text") or ""))
            for e in evidence_entries
        )
        if flat:
            out["evidence_text"] = flat
        elif model_evidence:
            out["evidence_text"] = model_evidence

        summary = str(out.get("summary") or "").strip()
        if (not summary) or summary.startswith(
            ("overlap", "vague", "conflict", "broken_handoff", "hard_to_assign", "问题")
        ):
            label = cat or "问题"
            out["summary"] = f"{label}：{matter or '未标注事项'}" + (
                f"（{'、'.join(deps)}）" if deps else ""
            )
            if evidence_entries:
                # 摘要里只点到部门与一句原文，避免又糊成长串
                tip = evidence_entries[0]
                tip_text = str(tip.get("text") or "").strip()
                tip_dept = str(tip.get("department") or "").strip()
                if tip_text:
                    out["summary"] = (
                        f"{out['summary']}。依据："
                        + (f"{tip_dept}「{tip_text}」" if tip_dept else tip_text)
                    )
        return out

    def _emit_from_row(self, row: dict[str, Any], *, strategy: str) -> None:
        row = self._backfill_row_from_items(row)
        departments = list(row.get("departments") or [])
        evidence_text = str(row.get("evidence_text") or row.get("summary") or "")
        confidence = str(row.get("confidence") or "medium")
        severity = normalize_severity(str(row.get("severity") or row.get("risk_level") or ""))
        if not severity:
            severity = _case_severity(
                confidence=confidence,
                departments=departments,
                evidence_text=evidence_text,
            )
        self._emit(
            category=str(row.get("category") or ""),
            matter=str(row.get("matter") or ""),
            summary=str(row.get("summary") or ""),
            departments=departments,
            evidence_text=evidence_text,
            evidence_entries=list(row.get("_evidence_entries") or []),
            confidence=confidence,
            severity=severity,
            severity_reason=str(row.get("severity_reason") or ""),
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
            # 「负责气象灾害防御规划相关工作」对象已点明，不送去强制报模糊
            if vague_re.search(probe) and not _only_named_related_work(probe):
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
                "2) possible_vague_lines：对象仍是空的才报 vague（有关…、相关事项/相关服务、配合做好有关…）。"
                "「负责」后已写明具体事项、只用「相关工作」收尾的不报；法规/规定/制度/文件/要求不报；"
                "不要因为句子短或带「必要时」就放过真正的空话；"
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
            cat = str(row.get("category") or "").strip().lower()
            if cat in {"omission", "coverage"}:
                continue
            matter = str(row.get("matter") or "").strip()
            deps = tuple(sorted(str(d) for d in (row.get("departments") or []) if d))
            approx = (cat, matter, deps)
            if approx in existing:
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
            cat = str(row.get("category") or "").strip().lower()
            if cat in {"omission", "coverage"}:
                continue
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
                    + "下面每条都是已检出含空泛词的原文。对象仍空（有关…、相关事项、配合做好有关…）才报 vague。"
                    + "「负责」后已写明具体事项、只用「相关工作」收尾的不要报。法规/规定/制度/文件/要求不要报。"
                    + "只输出 JSON 数组。"
                ),
                user_obj={
                    "lines": candidates["possible_vague_lines"],
                    "ask": (
                        "请对每条给出 vague finding（可多条）。"
                        "evidence_text 必须按「部门名：原文短句」摘录，勿重复同一句。"
                        "不要因为「必要时」「协调」「配合」就认为不算空泛。"
                    ),
                },
            )
            added_total += self._merge_llm_rows(rows, strategy="audit_agent_focused_vague")

        if not did:
            return None
        self.tool_trace.append({"tool": "oneshot_llm_focused", "added": added_total})
        return added_total

    def _drop_model_coverage_omissions(self) -> int:
        """丢掉模型抽样出来的覆盖遗漏，改由确定性覆盖检查产出。"""
        before = len(self.emitted)
        kept: list[StrategyHit] = []
        for h in self.emitted:
            if h.category == "omission" or h.channel == "coverage":
                continue
            if (h.strategy or "") in {
                "coverage_rule",
                "framework_coverage",
                "audit_agent_oneshot_coverage",
            }:
                continue
            kept.append(h)
        self.emitted = kept
        dropped = before - len(kept)
        if dropped:
            self.tool_trace.append(
                {"tool": "drop_model_coverage_omissions", "dropped": dropped}
            )
        return dropped

    def _matter_already_reported(self, category: str, matter: str) -> bool:
        matter = (matter or "").strip()
        for h in self.emitted:
            if h.category != category and not (
                category == "omission" and h.category == "omission"
            ):
                continue
            hm = (h.matter or "").strip()
            if not matter:
                return True
            if hm == matter or matter in hm or hm in matter:
                return True
        return False

    def _apply_structural_floor(self) -> int:
        """
        结构可算死的问题打底：重叠/冲突/模糊/悬空/衔接断裂/难定责。
        不吃覆盖清单；覆盖缺口另走 _apply_stable_coverage_gaps。
        """
        assists = general_judge(self.items, coverage_matters=None)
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
            if cat not in allow:
                continue
            matter = (rf.matter or "").strip()
            if self._matter_already_reported(cat, matter):
                continue
            deps = list(rf.departments or [])
            evidence_text = (rf.evidence[0].get("text") if rf.evidence else "") or ""
            confidence = rf.confidence or "high"
            self._emit(
                category=cat,
                matter=rf.matter,
                summary=rf.summary,
                departments=deps,
                evidence_text=evidence_text,
                evidence_entries=list(rf.evidence or []),
                confidence=confidence,
                severity=_case_severity(
                    confidence=confidence,
                    departments=deps,
                    evidence_text=evidence_text,
                ),
                strategy="audit_agent_structural_floor",
            )
            filled += 1
        if filled:
            self.tool_trace.append({"tool": "structural_floor", "filled": filled})
        return filled

    def _apply_stable_coverage_gaps(self) -> dict[str, Any]:
        """
        按启用覆盖清单确定性产出遗漏；数量过大时合并成 1 条汇总，避免待审队列每次被模型抽样成不同长度。
        """
        matters = [str(m).strip() for m in (self.coverage_matters or []) if str(m).strip()]
        if not matters:
            return {"total": 0, "emitted": 0, "mode": "off"}
        assists = general_judge(self.items, coverage_matters=matters)
        gaps = [
            rf
            for rf in assists
            if rf.category == "omission"
            and (rf.strategy or "") in {"coverage_rule", "framework_coverage"}
        ]
        gaps.sort(key=lambda rf: ((rf.matter or "").strip(), (rf.summary or "").strip()))
        total = len(gaps)
        if total == 0:
            self.tool_trace.append(
                {"tool": "stable_coverage_gaps", "total": 0, "emitted": 0, "mode": "empty"}
            )
            return {"total": 0, "emitted": 0, "mode": "empty"}

        limit = coverage_finding_limit()
        emitted = 0
        if limit == 0 or total <= limit:
            mode = "itemized"
            for rf in gaps:
                matter = (rf.matter or "").strip()
                if self._matter_already_reported("omission", matter):
                    continue
                deps = list(rf.departments or [])
                evidence_text = (rf.evidence[0].get("text") if rf.evidence else "") or ""
                confidence = rf.confidence or "medium"
                self._emit(
                    category="coverage",
                    matter=rf.matter,
                    summary=rf.summary,
                    departments=deps,
                    evidence_text=evidence_text,
                    evidence_entries=list(rf.evidence or []),
                    confidence=confidence,
                    severity="yellow",
                    severity_reason="覆盖清单事项未见主责认领，需确认是否漏写或由他处承担。",
                    strategy="audit_agent_stable_coverage",
                )
                emitted += 1
        else:
            mode = "aggregate"
            sample = [((rf.matter or "").strip()) for rf in gaps[:12] if (rf.matter or "").strip()]
            sample_txt = "；".join(sample)
            more = total - len(sample)
            summary = (
                f"工作覆盖检查：相对已启用清单，有 {total} 项未见主责认领。"
                f"示例：{sample_txt}"
                + (f"；另有 {more} 项未逐条展开。" if more > 0 else "。")
            )
            deps = sorted(
                {
                    d
                    for rf in gaps
                    for d in (rf.departments or [])
                    if d
                }
            )
            self._emit(
                category="coverage",
                matter=f"工作覆盖缺口（{total}项）",
                summary=summary,
                departments=deps,
                evidence_text=sample_txt,
                evidence_entries=[
                    {
                        "text": f"缺主责：{m}",
                        "from_channel": "coverage",
                        "source_display": "工作覆盖规则",
                    }
                    for m in sample
                ],
                confidence="medium",
                severity="yellow",
                severity_reason=(
                    f"启用覆盖清单共检出 {total} 项缺口；已合并展示以免抽样漂移。"
                ),
                strategy="audit_agent_stable_coverage",
            )
            emitted = 1

        meta = {
            "total": total,
            "emitted": emitted,
            "mode": mode,
            "limit": limit,
        }
        self.tool_trace.append({"tool": "stable_coverage_gaps", **meta})
        return meta

    def _assist_fill_missed_hard_hits(self) -> int:
        """
        可选：大模型主判后用结构检查补漏（默认关闭）。
        覆盖：overlap / conflict / broken_handoff / hard_to_assign / vague / suspended。
        覆盖清单遗漏不在这里补（已由 _apply_stable_coverage_gaps 确定性处理）。
        """
        if not hard_rule_assist_enabled():
            return 0
        # 结构打底已跑过；这里再扫一遍以防 assist 开关下的额外通道
        filled = self._apply_structural_floor()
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
        floor_filled = self._apply_structural_floor()
        coverage_meta = self._apply_stable_coverage_gaps()
        log_pipeline_step(
            "audit_agent.mock.hard_assist",
            output_data={
                "structural_floor": floor_filled,
                "coverage": coverage_meta,
                "count": len(self.emitted),
            },
        )
        self.tool_trace.append(
            {
                "tool": "run_hard_rule_assist",
                "hits": len(self.emitted),
                "structural_floor": floor_filled,
                "coverage": coverage_meta,
            }
        )
        self.tool_trace.append({"tool": "finish", "note": "mock"})
        dropped = self._sanitize_against_items()
        meta = {
            "mode": "mock",
            "steps": len(self.tool_trace),
            "emitted": len(self.emitted),
            "structural_floor": floor_filled,
            "coverage_gaps_total": coverage_meta.get("total", 0),
            "coverage_emitted": coverage_meta.get("emitted", 0),
            "coverage_mode": coverage_meta.get("mode", "off"),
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
                temperature=0.0,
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
        self._drop_model_coverage_omissions()
        floor_filled = self._apply_structural_floor()
        coverage_meta = self._apply_stable_coverage_gaps()
        dropped = self._sanitize_against_items()
        meta = {
            "mode": "agent",
            "steps": steps,
            "emitted": len(self.emitted),
            "structural_floor": floor_filled,
            "coverage_gaps_total": coverage_meta.get("total", 0),
            "coverage_emitted": coverage_meta.get("emitted", 0),
            "coverage_mode": coverage_meta.get("mode", "off"),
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
                # 对象已写明、只是「相关工作」收尾：模型常把这种句子误报成模糊
                touched: list[str] = []
                for i in self.items:
                    if hit.departments and i.department_name not in (hit.departments or []):
                        continue
                    text = i.duty_text or ""
                    title = i.matter_title or ""
                    touches = (
                        (matter and (matter in title or title in matter or matter in text or title in blob))
                        or (text and text[:12] in blob)
                    )
                    if touches:
                        touched.append(text)
                if touched and all(_only_named_related_work(t) for t in touched):
                    dropped += 1
                    self.tool_trace.append(
                        {
                            "tool": "sanitize_drop",
                            "reason": "vague_named_related_work",
                            "matter": matter,
                        }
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
            # 走补全逻辑：把模型摘录整理成「按部门分行」的证据，避免糊成一长串
            self._emit_from_row(
                {
                    "category": str(args.get("category") or ""),
                    "matter": str(args.get("matter") or ""),
                    "summary": str(args.get("summary") or ""),
                    "departments": list(args.get("departments") or []),
                    "evidence_text": str(args.get("evidence_text") or ""),
                    "confidence": str(args.get("confidence") or "medium"),
                    "severity": str(args.get("severity") or ""),
                    "severity_reason": str(args.get("severity_reason") or ""),
                },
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
        severity: str = "",
        severity_reason: str = "",
        evidence_entries: list[dict[str, Any]] | None = None,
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
        # 稳定主键：同类同事项同部门归并，避免用序号导致同题多次重跑对不齐
        dep_part = ",".join(sorted(str(d) for d in (departments or []) if d))
        key = f"{store_cat}:{(matter or summary[:24]).strip()}:{dep_part}"
        evidence: list[dict[str, Any]] = []
        for ev in evidence_entries or []:
            if not isinstance(ev, dict):
                continue
            text = str(ev.get("text") or "").strip()
            if not text:
                continue
            item = dict(ev)
            item.setdefault("from_channel", channel)
            item.setdefault("source_display", "材料原文")
            evidence.append(item)
        if not evidence and evidence_text:
            # 兜底：把扁平文本拆成可读条目，避免整坨糊在一起
            for dept, quote in _split_model_evidence_blob(evidence_text):
                evidence.append(
                    {
                        "department": dept,
                        "role": "",
                        "text": quote,
                        "from_channel": channel,
                        "source_display": "材料原文",
                    }
                )
            if not evidence:
                evidence.append(
                    {
                        "text": evidence_text.strip(),
                        "from_channel": channel,
                        "source_display": "材料原文",
                    }
                )
        deps = [d for d in departments if d]
        sev = normalize_severity(severity) or _case_severity(
            confidence=confidence or "high",
            departments=deps,
            evidence_text=evidence_text,
        )
        reason = explain_severity(
            severity=sev,
            confidence=confidence or "high",
            departments=deps,
            evidence_text=evidence_text,
            model_reason=severity_reason,
            category=store_cat,
        )
        self.emitted.append(
            StrategyHit(
                finding_key=key[:64],
                category=store_cat,
                matter=matter or summary[:80],
                summary=summary,
                departments=deps,
                evidence=evidence,
                channel=channel,
                confidence=confidence or "high",
                severity=sev,
                severity_reason=reason,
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
    """给硬规则兜底结果打标，便于告知用户。保留原 strategy（如 coverage_rule）以便溯源。"""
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
                # 保留原 channel/strategy（如 coverage / coverage_rule），便于定稿来源区分
                channel=h.channel or "structural",
                confidence=h.confidence,
                severity=h.severity
                or _case_severity(
                    confidence=h.confidence,
                    departments=list(h.departments or []),
                    evidence_text=summary,
                ),
                conflict_type=h.conflict_type,
                cluster_key=h.cluster_key,
                strategy=h.strategy or "hard_rule_fallback",
                score=h.score,
            )
        )
    return out
