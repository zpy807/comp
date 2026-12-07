import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  DutyEmpty,
  DutyHero,
  DutyPage,
  DutyPanel,
  DutyPill,
  DutySeg,
  DutyToolbar,
} from "./dutyUi.jsx";

/** 内置固定分类（与联审智能体口径一致；不再提供「问题类型」配置页）。 */
const BUILTIN_CHECK_TYPES = [
  { code: "omission", label: "遗漏", hint: "未指定责任人" },
  { code: "vague", label: "模糊", hint: "不明确，无法定责" },
  { code: "broken_handoff", label: "流程不完整", hint: "业务流程不完整，没有端对端" },
  { code: "conflict", label: "冲突", hint: "责任描述冲突" },
  { code: "coverage", label: "应管未管", hint: "该管的事项没人认领主责" },
  { code: "overlap", label: "重叠", hint: "同一事项多个主责" },
  { code: "hard_to_assign", label: "难定责", hint: "共同负责却未点名主责" },
  { code: "suspended", label: "悬空职责", hint: "只有配合没有主责" },
];

/** 待审队列分页：三千多条一次渲染会卡死页面 */
const INBOX_PAGE_SIZE = 50;

/** 新建规则时的内容模板；选模板会带上内置分类，表单不再强制选手填类型。 */
export const RULE_PRESETS = [
  {
    name: "职责表述模糊",
    check_type: "vague",
    intent: "发现「有关工作」「相关事项」等空话，无法落到具体部门和动作",
    decide: "材料中出现空泛职责表述、且看不出主责部门时，记为模糊",
    look_for: "有关,相关,配合做好,等事项",
    pass_example: "参谋部主办年度训练计划审核，后勤保障部配合保障器材",
    fail_example: "各部门配合做好有关工作",
  },
  {
    name: "同一事项双主责",
    check_type: "overlap",
    intent: "防止两个部门对同一事项都写主责",
    decide: "同一事项出现两个及以上主责部门时记为重叠",
    look_for: "主责,主办,牵头",
    pass_example: "参谋部主办，后勤保障部配合",
    fail_example: "参谋部与后勤保障部均主办同一审核事项",
  },
  {
    name: "事项无人主责",
    check_type: "omission",
    intent: "发现应有人负责的事项却没有主责部门",
    decide: "清单事项找不到明确主责部门时记为遗漏",
    look_for: "主责,负责",
    pass_example: "训练计划审核由参谋部主责",
    fail_example: "只写配合，未指定主责部门",
  },
  {
    name: "业务流程不完整",
    check_type: "broken_handoff",
    intent: "申报、呈报与审批、批复要能对上",
    decide: "有申报/呈报却无对应审批责任，或审批无上游来源时记为流程不完整",
    look_for: "申报,呈报,报送,审批,批复",
    pass_example: "下级呈报训练计划，参谋部负责审批",
    fail_example: "只写呈报，未写谁审批",
  },
  {
    name: "职责口径冲突",
    check_type: "conflict",
    intent: "同一事项在不同材料中说法互相矛盾",
    decide: "同一事项主责/权限表述明显不一致时记为冲突",
    look_for: "不得,禁止,主责",
    pass_example: "各材料对主责部门表述一致",
    fail_example: "一处写参谋部主办，另一处写后勤保障部主办",
  },
  {
    name: "该管事项无人认领",
    check_type: "coverage",
    intent: "该管的事项必须有人认领主责",
    decide: "关键词所列事项在材料中无人主责则记为应管未管",
    look_for: "训练计划,装备保障,值班交接",
    pass_example: "训练计划由参谋部主责",
    fail_example: "材料完全未涉及训练计划主责",
  },
];

/** 四入口来源：与后端 duty_engine.rule_source 对齐 */
const SOURCE_LABEL = {
  manual: "人工维护",
  power_list: "清单导入",
  knowledge_extract: "知识库抽取",
  knowledge_base: "知识库抽取",
  feedback: "飞轮",
  feedback_flywheel: "飞轮",
};

const SOURCE_HINT = {
  manual: "规则管理里手工新建或编辑",
  power_list: "从权责清单文件抽出",
  knowledge_extract: "从知识库文档抽出",
  knowledge_base: "从知识库文档抽出",
  feedback: "从人审反馈提炼",
  feedback_flywheel: "从人审反馈提炼",
};

const SEVERITY_LABEL = {
  major: "较重",
  minor: "一般",
};

function deptLabel(nodes, id) {
  if (id == null) return "未指定";
  const n = (nodes || []).find((x) => x.id === id);
  return n ? n.name : `#${id}`;
}

function quoteFromRefs(refs) {
  const list = Array.isArray(refs) ? refs : [];
  const quotes = list
    .map((r) => (r && (r.quote || r.ref || r.parent_text)) || "")
    .map((t) => String(t).trim())
    .filter(Boolean);
  return quotes[0] || "";
}

/** 从出处里抽出清单/文档文件名，例如 旌德县县级权责清单.xlsx#sheet=... */
function fileFromRefs(refs) {
  const list = Array.isArray(refs) ? refs : [];
  for (const r of list) {
    const span = String((r && (r.span_id || r.ref || r.doc_id)) || "").trim();
    if (!span) continue;
    const base = span.split("#")[0].trim();
    if (base && /\.[A-Za-z0-9]+$/.test(base)) return base;
  }
  return "";
}

function sourceSummary(ruleOrSug, { isSuggestion = false } = {}) {
  const prov = ruleOrSug.provenance || (ruleOrSug.definition || {}).provenance || {};
  const key =
    ruleOrSug.source_canon ||
    (prov.entry_raw || "") ||
    ruleOrSug.source ||
    prov.entry ||
    "";
  const entry =
    ruleOrSug.source_label ||
    SOURCE_LABEL[key] ||
    (isSuggestion ? key || "未知" : ruleOrSug.created_by ? `人工维护（${ruleOrSug.created_by}）` : "人工维护");
  const refs = isSuggestion
    ? ruleOrSug.source_refs
    : prov.source_refs || [];
  const file = fileFromRefs(refs);
  const hint =
    file ||
    ruleOrSug.source_hint ||
    SOURCE_HINT[key] ||
    SOURCE_HINT[ruleOrSug.source] ||
    "";
  const quote = quoteFromRefs(refs);
  return { entry, hint, quote };
}

function RuleCard({
  typeLabel,
  statusLabel,
  statusTone,
  owner,
  intent,
  decide,
  passExample,
  failExample,
  evidence,
  severity,
  sourceEntry,
  sourceHint,
  sourceQuote,
  scopeText,
  actions,
}) {
  const [open, setOpen] = useState(false);
  return (
    <article className="rw-rule">
      <header className="rw-rule__head">
        <div className="rw-rule__titles">
          <div className="rw-rule__tags">
            <DutyPill tone={statusTone}>{statusLabel}</DutyPill>
            <DutyPill>{typeLabel}</DutyPill>
            <DutyPill tone="muted">{owner}</DutyPill>
          </div>
        </div>
        {actions ? <div className="rw-rule__actions">{actions}</div> : null}
      </header>

      {intent ? <p className="rw-rule__intent">{intent}</p> : null}

      <div className="rw-rule__source">
        <span className="rw-k">来源</span>
        <span title={sourceHint || undefined}>
          {sourceEntry}
          {sourceHint ? ` — ${sourceHint}` : ""}
          {sourceQuote ? ` · 「${sourceQuote.slice(0, 72)}${sourceQuote.length > 72 ? "…" : ""}」` : ""}
        </span>
      </div>

      <button type="button" className="rw-rule__more" onClick={() => setOpen((v) => !v)}>
        {open ? "收起详情" : "查看判定与正反例"}
      </button>

      {open ? (
        <div className="rw-rule__detail">
          <div className="rw-rule__block">
            <span className="rw-k">怎样算违规</span>
            <p>{decide || "—"}</p>
          </div>
          <div className="rw-examples">
            <div className="rw-ex rw-ex--ok">
              <strong>合格写法（正例）</strong>
              <span>{passExample || "尚未填写"}</span>
            </div>
            <div className="rw-ex rw-ex--bad">
              <strong>不合格写法（反例）</strong>
              <span>{failExample || "尚未填写"}</span>
            </div>
          </div>
          <div className="rw-rule__meta-grid">
            <div>
              <span className="rw-k">证据要求</span>
              <span>{evidence || "—"}</span>
            </div>
            <div>
              <span className="rw-k">严重程度</span>
              <span>{SEVERITY_LABEL[severity] || severity || "—"}</span>
            </div>
            <div>
              <span className="rw-k">适用范围</span>
              <span>{scopeText || "—"}</span>
            </div>
          </div>
        </div>
      ) : null}
    </article>
  );
}

const emptyForm = {
  preset: "",
  name: "",
  check_type: "vague",
  owner_dept_id: "",
  intent: "",
  decide: "",
  look_for: "",
  pass_example: "",
  fail_example: "",
  evidence_need: "必须引用职责原文短句",
};

export function RulesWorkspace({
  api,
  wrap,
  setMsg,
  sceneCode,
  deptNodes,
  rules,
  suggestions,
  refreshImprove,
  refreshOrg,
}) {
  const [tab, setTab] = useState("library");
  const [filter, setFilter] = useState("enabled");
  const [deptFilter, setDeptFilter] = useState("");
  const [batchIncludeChildren, setBatchIncludeChildren] = useState(true);
  const [inboxDeptFilter, setInboxDeptFilter] = useState("");
  const [inboxIncludeChildren, setInboxIncludeChildren] = useState(true);
  const [inboxPage, setInboxPage] = useState(1);
  const [form, setForm] = useState(emptyForm);
  const [manualForm, setManualForm] = useState({ ...emptyForm, source_ref: "人工维护" });
  const [selectedSug, setSelectedSug] = useState(null);
  const [rejectNote, setRejectNote] = useState("范围或表述不当");
  const [powerExtractRules, setPowerExtractRules] = useState(true);
  const [powerInferHierarchy, setPowerInferHierarchy] = useState(true);
  const [powerBusy, setPowerBusy] = useState(false);
  const powerFileRef = useRef(null);

  const nodes = deptNodes || [];
  const typeLabel = (code) =>
    BUILTIN_CHECK_TYPES.find((t) => t.code === code)?.label || code || "未分类";

  const enabledCount = (rules || []).filter((r) => r.enabled).length;
  const pendingCount = (suggestions || []).filter((s) => s.status === "pending").length;

  const descendantIds = useMemo(() => {
    const byParent = new Map();
    for (const n of nodes) {
      const pid = n.parent_id == null ? null : Number(n.parent_id);
      if (!byParent.has(pid)) byParent.set(pid, []);
      byParent.get(pid).push(Number(n.id));
    }
    return (rootId) => {
      const ids = new Set([rootId]);
      const stack = [rootId];
      while (stack.length) {
        const cur = stack.pop();
        for (const kid of byParent.get(cur) || []) {
          if (!ids.has(kid)) {
            ids.add(kid);
            stack.push(kid);
          }
        }
      }
      return ids;
    };
  }, [nodes]);

  const childIdSet = useMemo(() => {
    if (!deptFilter || !batchIncludeChildren) return null;
    return descendantIds(Number(deptFilter));
  }, [deptFilter, batchIncludeChildren, descendantIds]);

  const inboxChildIdSet = useMemo(() => {
    if (!inboxDeptFilter || !inboxIncludeChildren) return null;
    return descendantIds(Number(inboxDeptFilter));
  }, [inboxDeptFilter, inboxIncludeChildren, descendantIds]);

  const visibleRules = useMemo(() => {
    let rows = rules || [];
    if (filter === "enabled") rows = rows.filter((r) => r.enabled);
    else if (filter === "disabled") rows = rows.filter((r) => !r.enabled);
    if (deptFilter) {
      const rootId = Number(deptFilter);
      rows = rows.filter((r) => {
        const oid = r.owner_dept_id == null ? null : Number(r.owner_dept_id);
        if (oid == null) return false;
        if (childIdSet) return childIdSet.has(oid);
        return oid === rootId;
      });
    }
    return rows;
  }, [rules, filter, deptFilter, childIdSet]);

  const batchTargetCount = useMemo(() => {
    if (!deptFilter) return { off: 0, on: 0 };
    const rootId = Number(deptFilter);
    let off = 0;
    let on = 0;
    for (const r of rules || []) {
      const oid = r.owner_dept_id == null ? null : Number(r.owner_dept_id);
      if (oid == null) continue;
      const hit = childIdSet ? childIdSet.has(oid) : oid === rootId;
      if (!hit) continue;
      if (r.enabled) on += 1;
      else off += 1;
    }
    return { off, on };
  }, [rules, deptFilter, childIdSet]);

  async function batchToggleByDept(enabled) {
    if (!sceneCode) throw new Error("请先选择组织结构");
    if (!deptFilter) throw new Error("请先选择部门");
    const r = await api.batchEnableRulesByDept(sceneCode, {
      owner_dept_id: Number(deptFilter),
      enabled,
      include_descendants: batchIncludeChildren,
    });
    const verb = enabled ? "生效" : "失效";
    const skip = (r.skipped || []).length;
    setMsg(
      `${r.owner_name || "该部门"}：已批量${verb} ${r.changed} 条` +
        (r.already ? `，本来就是该状态 ${r.already} 条` : "") +
        (skip ? `，跳过 ${skip} 条` : "")
    );
    await refreshImprove();
  }

  const pendingSugs = useMemo(
    () => (suggestions || []).filter((s) => s.status === "pending"),
    [suggestions]
  );

  const visiblePendingSugs = useMemo(() => {
    if (!inboxDeptFilter) return pendingSugs;
    const rootId = Number(inboxDeptFilter);
    const idSet = inboxChildIdSet || new Set([rootId]);
    return pendingSugs.filter((s) => {
      const oid = s.proposed_owner_dept_id == null ? null : Number(s.proposed_owner_dept_id);
      if (oid != null && idSet.has(oid)) return true;
      const scopeIds = (s.proposed_scope_dept_ids || []).map((x) => Number(x));
      return scopeIds.some((id) => idSet.has(id));
    });
  }, [pendingSugs, inboxDeptFilter, inboxChildIdSet]);

  const inboxPageCount = Math.max(1, Math.ceil(visiblePendingSugs.length / INBOX_PAGE_SIZE) || 1);
  const pagedPendingSugs = useMemo(() => {
    const page = Math.min(Math.max(inboxPage, 1), inboxPageCount);
    const start = (page - 1) * INBOX_PAGE_SIZE;
    return visiblePendingSugs.slice(start, start + INBOX_PAGE_SIZE);
  }, [visiblePendingSugs, inboxPage, inboxPageCount]);

  // 筛选变化时回到第一页，避免停在空白页
  useEffect(() => {
    setInboxPage(1);
  }, [inboxDeptFilter, inboxIncludeChildren, pendingSugs.length]);

  function setField(key, value) {
    setForm((prev) => ({ ...prev, [key]: value }));
  }

  function setManualField(key, value) {
    setManualForm((prev) => ({ ...prev, [key]: value }));
  }

  function applyPreset(name, target = "library") {
    const p = RULE_PRESETS.find((x) => x.name === name);
    const setter = target === "manual" ? setManualForm : setForm;
    if (!p) {
      setter((prev) => ({ ...prev, preset: "" }));
      return;
    }
    setter((prev) => ({
      ...prev,
      preset: name,
      name: p.name,
      check_type: p.check_type || "vague",
      intent: p.intent,
      decide: p.decide,
      look_for: p.look_for,
      pass_example: p.pass_example,
      fail_example: p.fail_example,
    }));
  }

  function resolveCheckType(from = form) {
    const code = String(from.check_type || "").trim();
    if (BUILTIN_CHECK_TYPES.some((t) => t.code === code)) return code;
    return "vague";
  }

  function buildDefinition(from = form, sourceRef = "人工新建") {
    const look = String(from.look_for || "")
      .split(/[,，、\n]/)
      .map((x) => x.trim())
      .filter(Boolean);
    return {
      intent: from.intent.trim() || from.name.trim(),
      applies_when: ["材料出现相关职责表述时"],
      look_for: look.length ? look : ["主责", "配合"],
      ask_claims: [
        { id: "excerpt", q: "材料中是否出现相关表述？列出原文短句" },
        { id: "roles", q: "相关事项的主责/配合分别是谁？" },
      ],
      pass_example: from.pass_example.trim() || "",
      fail_example: from.fail_example.trim() || "",
      exceptions: [],
      decide: from.decide.trim() || `若违反「${from.name}」则记为${typeLabel(from.check_type)}`,
      // 发现问题后的风险等级由审核大模型逐条判定，规则本身不再套类型严重度
      severity: "minor",
      evidence_need: from.evidence_need.trim() || "必须引用职责原文短句",
      detectors:
        from.check_type === "vague"
          ? { vague_patterns: look.length ? look : ["有关", "相关"] }
          : from.check_type === "coverage"
            ? { coverage_matters: look.length ? look : [from.name] }
            : {},
      provenance: { entry: "manual", source_refs: [{ ref: sourceRef }] },
    };
  }

  function lookForList(text) {
    return String(text || "")
      .split(/[,，、\n]/)
      .map((x) => x.trim())
      .filter(Boolean);
  }

  async function submitManualPending() {
    if (!manualForm.name.trim()) throw new Error("请填写规则名称");
    if (!manualForm.owner_dept_id) throw new Error("请选择归属部门");
    if (!manualForm.intent.trim()) throw new Error("请填写「查什么」");
    if (!manualForm.decide.trim()) throw new Error("请填写「怎样算违规」");
    const owner = Number(manualForm.owner_dept_id);
    const r = await api.createManualRuleSuggestion(sceneCode, {
      name: manualForm.name.trim(),
      check_type: resolveCheckType(manualForm),
      owner_dept_id: owner,
      intent: manualForm.intent.trim(),
      decide: manualForm.decide.trim(),
      look_for: lookForList(manualForm.look_for),
      pass_example: manualForm.pass_example.trim(),
      fail_example: manualForm.fail_example.trim(),
      evidence_need: manualForm.evidence_need.trim() || "必须引用职责原文短句",
      severity: "minor",
      source_ref: (manualForm.source_ref || "").trim() || "人工维护",
    });
    if (r.status && r.status !== "pending") {
      throw new Error(r.reject_reason || `未进入待审（${r.status}）`);
    }
    setMsg(`已提交待审：${manualForm.name.trim()}`);
    setManualForm({
      ...emptyForm,
      source_ref: "人工维护",
    });
    await refreshImprove();
  }

  async function deletePendingSuggestion(s) {
    if (!s?.id) return;
    if (s.status !== "pending") throw new Error("只能删除待审状态的规则");
    const title =
      (s.name && !String(s.name).startsWith("文档抽取") ? s.name : "") ||
      s.definition?.intent?.slice(0, 36) ||
      `${typeLabel(s.check_type)}草稿`;
    if (!window.confirm(`确定删除待审规则「${title}」？此操作不可恢复。`)) return;
    await api.deleteRuleSuggestion(s.id);
    if (selectedSug?.id === s.id) setSelectedSug(null);
    setMsg(`已删除待审规则：${title}`);
    await refreshImprove();
  }

  async function batchDecideVisiblePending(action) {
    if (!sceneCode) throw new Error("请先选择组织结构");
    const rows = visiblePendingSugs;
    if (!rows.length) throw new Error("当前筛选下没有待审规则");
    const scopeLabel = inboxDeptFilter
      ? deptLabel(nodes, Number(inboxDeptFilter))
      : "全部组织节点";
    const ids = rows.map((s) => s.id).filter(Boolean);
    if (action === "accept") {
      if (
        !window.confirm(
          `确定将「${scopeLabel}」当前列表中的 ${ids.length} 条待审规则全部接受并生效吗？`
        )
      ) {
        return;
      }
      const r = await api.batchDecideRuleSuggestions(sceneCode, {
        suggestion_ids: ids,
        action: "accept",
        note: "",
      });
      setMsg(
        `${scopeLabel}：批量生效 ${r.ok} 条` +
          (r.failed_count ? `，失败 ${r.failed_count} 条` : "")
      );
    } else if (action === "reject") {
      const note = window.prompt(
        `将拒绝「${scopeLabel}」当前列表中的 ${ids.length} 条待审规则，请填写原因：`,
        rejectNote || "范围或表述不当"
      );
      if (note == null) return;
      if (!String(note).trim()) throw new Error("批量拒绝必须填写原因");
      const r = await api.batchDecideRuleSuggestions(sceneCode, {
        suggestion_ids: ids,
        action: "reject",
        note: String(note).trim(),
      });
      setRejectNote(String(note).trim());
      setMsg(
        `${scopeLabel}：批量拒绝 ${r.ok} 条` +
          (r.failed_count ? `，失败 ${r.failed_count} 条` : "")
      );
    } else {
      throw new Error("未知批量操作");
    }
    setSelectedSug(null);
    await refreshImprove();
  }

  function scopeText(r) {
    const parts = [];
    if (r.scope_level === "*") parts.push("整树通用");
    else parts.push(`层级 ${r.scope_level || "部门"}`);
    if (r.scope_all_in_level) parts.push("本层全部");
    if ((r.scope_dept_ids || []).length) {
      parts.push((r.scope_dept_ids || []).map((id) => deptLabel(nodes, id)).join("、"));
    }
    return parts.join(" · ");
  }

  return (
    <DutyPage>
      <DutyHero
        title="规则管理"
        stats={[
          { value: enabledCount, label: "生效中" },
          { value: pendingCount, label: "待审" },
        ]}
      />

      <DutyToolbar
        left={
          <DutySeg
            value={tab}
            onChange={(id) => setTab(id === "types" ? "library" : id)}
            options={[
              { id: "library", label: "正式规则库" },
              { id: "inbox", label: `待审队列${pendingCount ? ` · ${pendingCount}` : ""}` },
              { id: "manual", label: "手工维护" },
              { id: "extract", label: "知识库抽取" },
              { id: "power", label: "从权责清单导入" },
            ]}
          />
        }
      />

      {tab === "library" && (
        <div className="du-body has-side rw-layout">
          <DutyPanel className="du-stage">
            <div className="rw-toolbar rw-toolbar--batch">
              <DutySeg
                value={filter}
                onChange={setFilter}
                options={[
                  { id: "all", label: "全部" },
                  { id: "enabled", label: "生效" },
                  { id: "disabled", label: "已失效" },
                ]}
              />
              <label className="rw-dept-filter">
                按部门
                <select value={deptFilter} onChange={(e) => setDeptFilter(e.target.value)}>
                  <option value="">全部部门</option>
                  {nodes.map((n) => (
                    <option key={n.id} value={n.id}>
                      {n.name}
                      {n.level_type === "office" ? "（处室）" : ""}
                    </option>
                  ))}
                </select>
              </label>
              <label className="od-check rw-batch-check">
                <input
                  type="checkbox"
                  checked={batchIncludeChildren}
                  onChange={(e) => setBatchIncludeChildren(e.target.checked)}
                  disabled={!deptFilter}
                />
                含下级处室
              </label>
              <div className="rw-batch-actions">
                <button
                  type="button"
                  className="primary"
                  disabled={!deptFilter || batchTargetCount.off === 0}
                  title={!deptFilter ? "先选部门" : `将该部门下 ${batchTargetCount.off} 条失效规则生效`}
                  onClick={() => wrap(() => batchToggleByDept(true))}
                >
                  批量生效{deptFilter ? `（${batchTargetCount.off}）` : ""}
                </button>
                <button
                  type="button"
                  className="ghost"
                  disabled={!deptFilter || batchTargetCount.on === 0}
                  title={!deptFilter ? "先选部门" : `将该部门下 ${batchTargetCount.on} 条生效规则失效`}
                  onClick={() => wrap(() => batchToggleByDept(false))}
                >
                  批量失效{deptFilter ? `（${batchTargetCount.on}）` : ""}
                </button>
              </div>
            </div>
            {!visibleRules.length ? (
              <DutyEmpty title="还没有正式规则" />
            ) : (
              <div className="rw-rule-list">
                {visibleRules.map((r) => {
                  const d = r.definition || {};
                  const src = sourceSummary(r);
                  return (
                    <RuleCard
                      key={r.id}
                      typeLabel={typeLabel(r.check_type)}
                      statusLabel={r.enabled ? "生效中" : "已失效"}
                      statusTone={r.enabled ? "ok" : "danger"}
                      owner={deptLabel(nodes, r.owner_dept_id)}
                      intent={d.intent}
                      decide={d.decide}
                      passExample={d.pass_example}
                      failExample={d.fail_example}
                      evidence={d.evidence_need}
                      severity={d.severity}
                      sourceEntry={src.entry}
                      sourceHint={src.hint}
                      sourceQuote={src.quote}
                      scopeText={scopeText(r)}
                      actions={
                        <button
                          type="button"
                          className={r.enabled ? "ghost" : "primary"}
                          onClick={() =>
                            wrap(async () => {
                              await api.patchRule(r.id, { enabled: !r.enabled });
                              setMsg(r.enabled ? `已失效：${r.name || r.rule_key}` : `已生效：${r.name || r.rule_key}`);
                              await refreshImprove();
                            })
                          }
                        >
                          {r.enabled ? "失效" : "重新生效"}
                        </button>
                      }
                    />
                  );
                })}
              </div>
            )}
          </DutyPanel>

          <aside className="card du-side rw-side">
            <div className="od-kicker">新建</div>
            <h3>人工新建规则</h3>

            <label>
              选用模板（可选）
              <select value={form.preset} onChange={(e) => applyPreset(e.target.value, "library")}>
                <option value="">不使用模板，自己填写</option>
                {RULE_PRESETS.map((p) => (
                  <option key={p.name} value={p.name}>
                    {p.name}（{typeLabel(p.check_type)}）
                  </option>
                ))}
              </select>
            </label>

            <label>
              规则名称
              <input
                value={form.name}
                onChange={(e) => setField("name", e.target.value)}
                placeholder="例如：职责表述模糊"
              />
            </label>
            {form.preset ? (
              <p className="rw-field-tip">
                选用模板后按内置分类「{typeLabel(resolveCheckType(form))}」归档；联审具体报什么问题仍由大模型判定。
              </p>
            ) : (
              <p className="rw-field-tip">
                不必选手填问题类型；未选模板时默认按「模糊」归档，联审分类由大模型按材料判定。
              </p>
            )}

            <label>
              归属部门
              <select
                value={form.owner_dept_id}
                onChange={(e) => setField("owner_dept_id", e.target.value)}
              >
                <option value="">请选择</option>
                {nodes.map((n) => (
                  <option key={n.id} value={n.id}>
                    {n.name}
                  </option>
                ))}
              </select>
            </label>

            <label>
              查什么
              <textarea
                rows={2}
                value={form.intent}
                onChange={(e) => setField("intent", e.target.value)}
                placeholder="这条规则在审核时要盯的问题"
              />
            </label>

            <label>
              怎样算违规
              <textarea
                rows={2}
                value={form.decide}
                onChange={(e) => setField("decide", e.target.value)}
                placeholder="满足什么条件就算命中"
              />
            </label>

            <label>
              合格写法（正例）
              <textarea
                rows={2}
                value={form.pass_example}
                onChange={(e) => setField("pass_example", e.target.value)}
                placeholder="一段算合格的职责原文示例"
              />
            </label>
            <label>
              不合格写法（反例）
              <textarea
                rows={2}
                value={form.fail_example}
                onChange={(e) => setField("fail_example", e.target.value)}
                placeholder="一段算违规的写法示例"
              />
            </label>

            <label>
              线索词（逗号分隔）
              <input
                value={form.look_for}
                onChange={(e) => setField("look_for", e.target.value)}
                placeholder="主责,配合,有关"
              />
            </label>

            <button
              type="button"
              className="primary"
              onClick={() =>
                wrap(async () => {
                  if (!form.name.trim()) throw new Error("请填写规则名称");
                  if (!form.owner_dept_id) throw new Error("请选择归属部门");
                  if (!form.intent.trim()) throw new Error("请填写「查什么」");
                  if (!form.decide.trim()) throw new Error("请填写「怎样算违规」");
                  const owner = Number(form.owner_dept_id);
                  const name = form.name.trim();
                  const checkType = resolveCheckType(form);
                  await api.createRule(sceneCode, {
                    // 覆盖代号默认=名称；始终下级覆盖上级
                    rule_key: name,
                    name,
                    check_type: checkType,
                    owner_dept_id: owner,
                    scope_level: "department",
                    scope_dept_ids: [owner],
                    scope_all_in_level: false,
                    overrides_parent: true,
                    enabled: true,
                    definition: buildDefinition({ ...form, check_type: checkType }, "人工新建"),
                  });
                  setMsg("规则已创建并生效");
                  setForm({ ...emptyForm });
                  await refreshImprove();
                })
              }
            >
              创建并生效
            </button>
          </aside>
        </div>
      )}

      {tab === "inbox" && (
        <div className="du-body rw-layout">
          <DutyPanel className="du-stage">
            <div className="rw-toolbar">
              <label className="rw-dept-filter">
                按组织
                <select
                  value={inboxDeptFilter}
                  onChange={(e) => {
                    setInboxDeptFilter(e.target.value);
                    setInboxPage(1);
                  }}
                >
                  <option value="">全部组织节点</option>
                  {nodes.map((n) => (
                    <option key={n.id} value={n.id}>
                      {n.name}
                      {n.level_type === "office" ? "（处室）" : ""}
                    </option>
                  ))}
                </select>
              </label>
              <label className="od-check rw-batch-check">
                <input
                  type="checkbox"
                  checked={inboxIncludeChildren}
                  onChange={(e) => setInboxIncludeChildren(e.target.checked)}
                  disabled={!inboxDeptFilter}
                />
                含下级
              </label>
              {inboxDeptFilter ? (
                <span className="rw-field-tip" style={{ margin: 0 }}>
                  当前 {visiblePendingSugs.length} / {pendingSugs.length} 条
                </span>
              ) : null}
              <div className="rw-batch-actions">
                <button
                  type="button"
                  className="primary"
                  disabled={visiblePendingSugs.length === 0}
                  title={`将当前筛选下全部 ${visiblePendingSugs.length} 条接受生效（不只是本页）`}
                  onClick={() => wrap(() => batchDecideVisiblePending("accept"))}
                >
                  批量生效（{visiblePendingSugs.length}）
                </button>
                <button
                  type="button"
                  className="ghost"
                  disabled={visiblePendingSugs.length === 0}
                  title={`将当前筛选下全部 ${visiblePendingSugs.length} 条拒绝（不只是本页）`}
                  onClick={() => wrap(() => batchDecideVisiblePending("reject"))}
                >
                  批量拒绝（{visiblePendingSugs.length}）
                </button>
              </div>
            </div>
            {!pendingSugs.length ? (
              <DutyEmpty title="待审队列是空的" />
            ) : !visiblePendingSugs.length ? (
              <DutyEmpty title="该组织下没有待审规则" />
            ) : (
              <div className="rw-rule-list">
                {pagedPendingSugs.map((s) => {
                  const d = s.definition || {};
                  const src = sourceSummary(s, { isSuggestion: true });
                  const shortLabel =
                    String(d.intent || s.name || typeLabel(s.check_type) || "规则")
                      .trim()
                      .slice(0, 40) || "规则";
                  return (
                    <RuleCard
                      key={s.id}
                      typeLabel={typeLabel(s.check_type)}
                      statusLabel="待审"
                      statusTone="warn"
                      owner={deptLabel(nodes, s.proposed_owner_dept_id)}
                      intent={d.intent}
                      decide={d.decide}
                      passExample={d.pass_example}
                      failExample={d.fail_example}
                      evidence={d.evidence_need}
                      severity={d.severity}
                      sourceEntry={src.entry}
                      sourceHint={src.hint}
                      sourceQuote={src.quote}
                      scopeText={
                        s.proposed_scope_level === "*"
                          ? "整树"
                          : deptLabel(nodes, s.proposed_owner_dept_id)
                      }
                      actions={
                        <>
                          <button
                            type="button"
                            className="primary"
                            onClick={() =>
                              wrap(async () => {
                                await api.decideRuleSuggestion(s.id, "accept");
                                setMsg(`已接受并生效：${shortLabel}`);
                                await refreshImprove();
                              })
                            }
                          >
                            接受生效
                          </button>
                          <button
                            type="button"
                            className="ghost"
                            onClick={() => {
                              setSelectedSug(s);
                              setRejectNote("范围或表述不当");
                            }}
                          >
                            拒绝
                          </button>
                          <button
                            type="button"
                            className="danger"
                            onClick={() => wrap(() => deletePendingSuggestion(s))}
                          >
                            删除
                          </button>
                        </>
                      }
                    />
                  );
                })}
              </div>
            )}

            {visiblePendingSugs.length > INBOX_PAGE_SIZE ? (
              <div className="rw-pager">
                <button
                  type="button"
                  className="ghost"
                  disabled={inboxPage <= 1}
                  onClick={() => setInboxPage((p) => Math.max(1, p - 1))}
                >
                  上一页
                </button>
                <span className="rw-field-tip" style={{ margin: 0 }}>
                  第 {inboxPage} / {inboxPageCount} 页（每页 {INBOX_PAGE_SIZE} 条，共 {visiblePendingSugs.length} 条）
                </span>
                <button
                  type="button"
                  className="ghost"
                  disabled={inboxPage >= inboxPageCount}
                  onClick={() => setInboxPage((p) => Math.min(inboxPageCount, p + 1))}
                >
                  下一页
                </button>
              </div>
            ) : null}

            {selectedSug ? (
              <div className="rw-reject-bar">
                <span>拒绝待审稿</span>
                <input value={rejectNote} onChange={(e) => setRejectNote(e.target.value)} />
                <button
                  type="button"
                  className="ghost"
                  onClick={() =>
                    wrap(async () => {
                      if (!rejectNote.trim()) throw new Error("请填写拒绝原因");
                      await api.decideRuleSuggestion(selectedSug.id, "reject", rejectNote.trim());
                      setMsg("已拒绝");
                      setSelectedSug(null);
                      await refreshImprove();
                    })
                  }
                >
                  确认拒绝
                </button>
                <button type="button" className="ghost" onClick={() => setSelectedSug(null)}>
                  取消
                </button>
              </div>
            ) : null}
          </DutyPanel>
        </div>
      )}


      {tab === "manual" && (
        <div className="du-body rw-layout">
          <DutyPanel className="du-stage rw-manual-form">
            <div className="od-kicker">新建</div>
            <h3>手工维护规则</h3>

            <label>
              选用模板（可选）
              <select
                value={manualForm.preset}
                onChange={(e) => applyPreset(e.target.value, "manual")}
              >
                <option value="">不使用模板，自己填写</option>
                {RULE_PRESETS.map((p) => (
                  <option key={p.name} value={p.name}>
                    {p.name}（{typeLabel(p.check_type)}）
                  </option>
                ))}
              </select>
            </label>

            <label>
              规则名称
              <input
                value={manualForm.name}
                onChange={(e) => setManualField("name", e.target.value)}
                placeholder="例如：职责表述模糊"
              />
            </label>
            {manualForm.preset ? (
              <p className="rw-field-tip">
                选用模板后按内置分类「{typeLabel(resolveCheckType(manualForm))}」归档；联审具体报什么问题仍由大模型判定。
              </p>
            ) : (
              <p className="rw-field-tip">
                不必选手填问题类型；未选模板时默认按「模糊」归档，联审分类由大模型按材料判定。
              </p>
            )}

            <label>
              归属部门
              <select
                value={manualForm.owner_dept_id}
                onChange={(e) => setManualField("owner_dept_id", e.target.value)}
              >
                <option value="">请选择</option>
                {nodes.map((n) => (
                  <option key={n.id} value={n.id}>
                    {n.name}
                  </option>
                ))}
              </select>
            </label>

            <label>
              出处
              <input
                value={manualForm.source_ref || ""}
                onChange={(e) => setManualField("source_ref", e.target.value)}
                placeholder="如 制度§3.2 或文档名"
              />
            </label>

            <label>
              查什么
              <textarea
                rows={2}
                value={manualForm.intent}
                onChange={(e) => setManualField("intent", e.target.value)}
                placeholder="这条规则在审核时要盯的问题"
              />
            </label>

            <label>
              怎样算违规
              <textarea
                rows={2}
                value={manualForm.decide}
                onChange={(e) => setManualField("decide", e.target.value)}
                placeholder="满足什么条件就算命中"
              />
            </label>

            <label>
              合格写法（正例）
              <textarea
                rows={2}
                value={manualForm.pass_example}
                onChange={(e) => setManualField("pass_example", e.target.value)}
                placeholder="一段算合格的职责原文示例"
              />
            </label>
            <label>
              不合格写法（反例）
              <textarea
                rows={2}
                value={manualForm.fail_example}
                onChange={(e) => setManualField("fail_example", e.target.value)}
                placeholder="一段算违规的写法示例"
              />
            </label>

            <label>
              线索词（逗号分隔）
              <input
                value={manualForm.look_for}
                onChange={(e) => setManualField("look_for", e.target.value)}
                placeholder="主责,配合,有关"
              />
            </label>

            <label>
              证据要求
              <input
                value={manualForm.evidence_need}
                onChange={(e) => setManualField("evidence_need", e.target.value)}
                placeholder="必须引用职责原文短句"
              />
            </label>

            <button type="button" className="primary" onClick={() => wrap(submitManualPending)}>
              提交待审
            </button>
          </DutyPanel>
        </div>
      )}

      {tab === "extract" && (
        <div className="du-body rw-layout">
          <DutyPanel className="du-stage">
            <div className="od-kicker">抽取</div>
            <h3>从知识库抽取规则</h3>
            <div className="actions" style={{ marginTop: 16 }}>
              <button
                type="button"
                className="primary"
                onClick={() =>
                  wrap(async () => {
                    const r = await api.extractRulesFromKb(sceneCode, {});
                    const n = r.count || 0;
                    const p = r.pending || 0;
                    if (!n) {
                      setMsg(
                        "未抽到规则：请先在知识库入库制度文档，或检查文档是否含「应当/不得/负责」等条款"
                      );
                    } else {
                      setMsg(`抽取完成：共 ${n} 条，待审 ${p} 条`);
                      setTab("inbox");
                    }
                    await refreshImprove();
                  })
                }
              >
                扫描知识库并抽取
              </button>
              <button type="button" className="ghost" onClick={() => setTab("inbox")}>
                查看待审队列
              </button>
            </div>
          </DutyPanel>
        </div>
      )}

      {tab === "power" && (
        <div className="du-body rw-layout">
          <DutyPanel className="du-stage">
            <div className="od-kicker">导入</div>
            <h3>从权责清单导入</h3>
            <label className="od-check">
              <input
                type="checkbox"
                checked={powerExtractRules}
                onChange={(e) => setPowerExtractRules(e.target.checked)}
              />
              生成覆盖/重叠规则草稿（待审，不直接启用）
            </label>
            <label className="od-check">
              <input
                type="checkbox"
                checked={powerInferHierarchy}
                onChange={(e) => setPowerInferHierarchy(e.target.checked)}
              />
              智能推断组织层级（大模型识别上下级；失败时仍按扁平挂根）
            </label>
            <div className="actions" style={{ marginTop: 16 }}>
              <input
                ref={powerFileRef}
                type="file"
                hidden
                accept=".xlsx,.xlsm,.docx,.doc,.pdf,.csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/pdf,text/csv"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  e.target.value = "";
                  if (!file) return;
                  wrap(async () => {
                    if (!sceneCode) throw new Error("请先选择组织结构");
                    setPowerBusy(true);
                    try {
                      const r = await api.bootstrapFromPowerListFile(sceneCode, file, {
                        extractRules: powerExtractRules,
                        forceCreateOrg: true,
                        inferOrgHierarchy: powerInferHierarchy,
                      });
                      if (typeof refreshOrg === "function") await refreshOrg(sceneCode);
                      await refreshImprove();
                      const orgCreated = r?.org?.created ?? 0;
                      const parents = r?.parse?.parent_count ?? 0;
                      const pending = r?.rules?.pending ?? 0;
                      const hier = r?.org?.hierarchy;
                      const hierNote =
                        hier?.applied
                          ? `，已推断层级${hier.reparented ? `（改挂 ${hier.reparented}）` : ""}`
                          : powerInferHierarchy
                            ? "，层级推断未生效（已扁平挂根）"
                            : "";
                      setMsg(
                        `权责清单已导入：新建/补齐组织 ${orgCreated} 个节点，解析主项 ${parents} 条` +
                          hierNote +
                          (powerExtractRules ? `，待审规则 ${pending} 条` : "") +
                          "（未写入材料库）"
                      );
                      if (powerExtractRules && pending) setTab("inbox");
                    } finally {
                      setPowerBusy(false);
                    }
                  });
                }}
              />
              <button
                type="button"
                className="primary"
                disabled={powerBusy || !sceneCode}
                onClick={() => powerFileRef.current?.click()}
              >
                {powerBusy ? "正在导入…" : "选择清单文件"}
              </button>
              <button type="button" className="ghost" onClick={() => setTab("inbox")}>
                查看待审队列
              </button>
            </div>
          </DutyPanel>
        </div>
      )}

    </DutyPage>
  );
}
