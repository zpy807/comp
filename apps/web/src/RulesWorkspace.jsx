import React, { useMemo, useRef, useState } from "react";
import {
  DutyEmpty,
  DutyHero,
  DutyPage,
  DutyPanel,
  DutyPill,
  DutySeg,
  DutyToolbar,
} from "./dutyUi.jsx";

/** 内置兜底（接口未返回时用）；正式以服务端问题类型为准。 */
const FALLBACK_TYPES = [
  { code: "overlap", label: "重叠", hint: "同一事项多个主责", severity_default: "major" },
  { code: "omission", label: "遗漏", hint: "该有人管却没人管", severity_default: "minor" },
  { code: "vague", label: "模糊", hint: "写法空泛，落不了责", severity_default: "minor" },
  { code: "broken_handoff", label: "衔接断裂", hint: "申报与审批对不上", severity_default: "minor" },
  { code: "conflict", label: "冲突", hint: "说法互相打架", severity_default: "major" },
  { code: "coverage", label: "工作覆盖", hint: "常见事项应有主责", severity_default: "minor" },
  { code: "hard_to_assign", label: "难定责", hint: "写了也分不清谁干", severity_default: "major" },
];

/** 新建规则时的内容模板（名称/查什么等）；问题类型来自配置。 */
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
    name: "申报与审批衔接断裂",
    check_type: "broken_handoff",
    intent: "申报、呈报与审批、批复要能对上",
    decide: "有申报/呈报却无对应审批责任，或审批无上游来源时记为衔接断裂",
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
    name: "常见工作应有主责",
    check_type: "coverage",
    intent: "常见应管事项（可在关键词里列）必须有人主责",
    decide: "关键词所列事项在材料中无人主责则记为覆盖缺口",
    look_for: "训练计划,装备保障,值班交接",
    pass_example: "训练计划由参谋部主责",
    fail_example: "材料完全未涉及训练计划主责",
  },
];

/** 三入口来源：与后端 duty_engine.rule_source 对齐 */
const SOURCE_LABEL = {
  manual: "人工",
  knowledge_extract: "知识库/清单抽取",
  knowledge_base: "知识库/清单抽取",
  power_list: "知识库/清单抽取",
  feedback: "联审反馈提炼",
  feedback_flywheel: "联审反馈提炼",
};

const SOURCE_HINT = {
  manual: "规则管理里手工新建/编辑；新建默认可直接生效",
  knowledge_extract: "文档或权责清单抽出的草稿 → 待审台",
  knowledge_base: "文档或权责清单抽出的草稿 → 待审台",
  power_list: "文档或权责清单抽出的草稿 → 待审台",
  feedback: "人工确认 finding 后提炼的草稿 → 待审台（不自动生效）",
  feedback_flywheel: "人工确认 finding 后提炼的草稿 → 待审台（不自动生效）",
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

function sourceSummary(ruleOrSug, { isSuggestion = false } = {}) {
  const key =
    ruleOrSug.source_canon ||
    ruleOrSug.source ||
    (ruleOrSug.provenance || {}).entry ||
    ((ruleOrSug.definition || {}).provenance || {}).entry ||
    "";
  const entry =
    ruleOrSug.source_label ||
    SOURCE_LABEL[key] ||
    (isSuggestion ? key || "未知" : ruleOrSug.created_by ? `人工（${ruleOrSug.created_by}）` : "人工");
  const hint = ruleOrSug.source_hint || SOURCE_HINT[key] || SOURCE_HINT[ruleOrSug.source] || "";
  const quote = isSuggestion
    ? quoteFromRefs(ruleOrSug.source_refs)
    : quoteFromRefs(
        (ruleOrSug.provenance || (ruleOrSug.definition || {}).provenance || {}).source_refs || []
      );
  return { entry, hint, quote };
}

function RuleCard({
  title,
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
          <h3 className="rw-rule__title">{title}</h3>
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

const emptyTypeForm = {
  code: "",
  label: "",
  hint: "",
  severity_default: "minor",
  sort_order: 100,
};

export function RulesWorkspace({
  api,
  wrap,
  setMsg,
  sceneCode,
  deptNodes,
  rules,
  suggestions,
  checkTypes,
  refreshImprove,
  refreshOrg,
}) {
  const [tab, setTab] = useState("library");
  const [filter, setFilter] = useState("enabled");
  const [deptFilter, setDeptFilter] = useState("");
  const [batchIncludeChildren, setBatchIncludeChildren] = useState(true);
  const [inboxDeptFilter, setInboxDeptFilter] = useState("");
  const [inboxIncludeChildren, setInboxIncludeChildren] = useState(true);
  const [form, setForm] = useState(emptyForm);
  const [manualForm, setManualForm] = useState({ ...emptyForm, source_ref: "人工维护" });
  const [typeForm, setTypeForm] = useState(emptyTypeForm);
  const [editingTypeId, setEditingTypeId] = useState(null);
  const [selectedSug, setSelectedSug] = useState(null);
  const [rejectNote, setRejectNote] = useState("范围或表述不当");
  const [powerExtractRules, setPowerExtractRules] = useState(true);
  const [powerBusy, setPowerBusy] = useState(false);
  const powerFileRef = useRef(null);

  const nodes = deptNodes || [];
  const typeRows = useMemo(() => {
    const rows = Array.isArray(checkTypes) && checkTypes.length ? checkTypes : FALLBACK_TYPES;
    return [...rows].sort((a, b) => (a.sort_order || 100) - (b.sort_order || 100) || (a.id || 0) - (b.id || 0));
  }, [checkTypes]);
  const enabledTypes = useMemo(() => typeRows.filter((t) => t.enabled !== false), [typeRows]);

  const typeLabel = (code) =>
    typeRows.find((t) => t.code === code)?.label || code || "未分类";
  const typeHint = (code) => typeRows.find((t) => t.code === code)?.hint || "";
  const typeSeverity = (code) =>
    typeRows.find((t) => t.code === code)?.severity_default || "minor";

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
    const hasType = enabledTypes.some((t) => t.code === p.check_type);
    setter((prev) => ({
      ...prev,
      preset: name,
      name: p.name,
      check_type: hasType ? p.check_type : enabledTypes[0]?.code || p.check_type,
      intent: p.intent,
      decide: p.decide,
      look_for: p.look_for,
      pass_example: p.pass_example,
      fail_example: p.fail_example,
    }));
  }

  function buildDefinition(from = form, sourceRef = "人工新建") {
    const look = String(from.look_for || "")
      .split(/[,，、\n]/)
      .map((x) => x.trim())
      .filter(Boolean);
    const severity = typeSeverity(from.check_type);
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
      severity,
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
    if (!manualForm.check_type) throw new Error("请选择问题类型");
    const owner = Number(manualForm.owner_dept_id);
    const r = await api.createManualRuleSuggestion(sceneCode, {
      name: manualForm.name.trim(),
      check_type: manualForm.check_type,
      owner_dept_id: owner,
      intent: manualForm.intent.trim(),
      decide: manualForm.decide.trim(),
      look_for: lookForList(manualForm.look_for),
      pass_example: manualForm.pass_example.trim(),
      fail_example: manualForm.fail_example.trim(),
      evidence_need: manualForm.evidence_need.trim() || "必须引用职责原文短句",
      severity: typeSeverity(manualForm.check_type),
      source_ref: (manualForm.source_ref || "").trim() || "人工维护",
    });
    if (r.status && r.status !== "pending") {
      throw new Error(r.reject_reason || `未进入待审（${r.status}）`);
    }
    setMsg(`已提交待审：${manualForm.name.trim()}`);
    setManualForm({
      ...emptyForm,
      check_type: enabledTypes[0]?.code || "vague",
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

  function resetTypeEditor() {
    setEditingTypeId(null);
    setTypeForm(emptyTypeForm);
  }

  function startEditType(t) {
    setEditingTypeId(t.id);
    setTypeForm({
      code: t.code,
      label: t.label || "",
      hint: t.hint || "",
      severity_default: t.severity_default || "minor",
      sort_order: t.sort_order ?? 100,
    });
  }

  return (
    <DutyPage>
      <DutyHero
        title="规则管理"
        desc="规则告诉审核「查什么、怎样算违规」。来源三入口：人工（新建默认可直接生效）；知识库/清单抽取与联审反馈提炼先进待审，接受后才生效。同名规则在下级自动覆盖上级。"
        stats={[
          { value: enabledCount, label: "生效中" },
          { value: pendingCount, label: "待审" },
          { value: enabledTypes.length, label: "问题类型" },
        ]}
      />

      <DutyToolbar
        left={
          <DutySeg
            value={tab}
            onChange={setTab}
            options={[
              { id: "library", label: "正式规则库" },
              { id: "inbox", label: `待审队列${pendingCount ? ` · ${pendingCount}` : ""}` },
              { id: "types", label: "问题类型" },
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
              <DutyEmpty title="还没有正式规则">
                <p>右侧可选用默认模板新建；或到待审队列接受知识库草稿。</p>
              </DutyEmpty>
            ) : (
              <div className="rw-rule-list">
                {visibleRules.map((r) => {
                  const d = r.definition || {};
                  const src = sourceSummary(r);
                  return (
                    <RuleCard
                      key={r.id}
                      title={r.name || r.rule_key}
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
            <p className="lead">保存后立即生效。同名规则在下级自动覆盖上级，无需另填代号。</p>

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

            <label>
              问题类型
              <select value={form.check_type} onChange={(e) => setField("check_type", e.target.value)}>
                {enabledTypes.map((c) => (
                  <option key={c.code} value={c.code}>
                    {c.label}
                    {c.hint ? ` — ${c.hint}` : ""}
                  </option>
                ))}
              </select>
            </label>
            {typeHint(form.check_type) ? (
              <p className="rw-field-tip">{typeHint(form.check_type)}</p>
            ) : null}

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
            <p className="rw-field-tip">审核时给模型和人看「这条规则的目的」。</p>

            <label>
              怎样算违规
              <textarea
                rows={2}
                value={form.decide}
                onChange={(e) => setField("decide", e.target.value)}
                placeholder="满足什么条件就算命中"
              />
            </label>
            <p className="rw-field-tip">判定对错的尺子；命中后会出现在审核意见里。</p>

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
                  if (!form.check_type) throw new Error("请选择问题类型");
                  const owner = Number(form.owner_dept_id);
                  const name = form.name.trim();
                  await api.createRule(sceneCode, {
                    // 覆盖代号默认=名称；始终下级覆盖上级
                    rule_key: name,
                    name,
                    check_type: form.check_type,
                    owner_dept_id: owner,
                    scope_level: "department",
                    scope_dept_ids: [owner],
                    scope_all_in_level: false,
                    overrides_parent: true,
                    enabled: true,
                    definition: buildDefinition(form, "人工新建"),
                  });
                  setMsg("规则已创建并生效");
                  setForm({
                    ...emptyForm,
                    check_type: enabledTypes[0]?.code || "vague",
                  });
                  await refreshImprove();
                })
              }
            >
              创建并生效
            </button>
          </aside>
        </div>
      )}

      {tab === "types" && (
        <div className="du-body has-side rw-layout">
          <DutyPanel className="du-stage">
            {!typeRows.length ? (
              <DutyEmpty title="还没有问题类型">
                <p>右侧新增一条，或刷新以加载系统默认类型。</p>
              </DutyEmpty>
            ) : (
              <div className="rw-rule-list">
                {typeRows.map((t) => (
                  <article key={t.id || t.code} className="rw-rule">
                    <header className="rw-rule__head">
                      <div className="rw-rule__titles">
                        <h3 className="rw-rule__title">{t.label}</h3>
                        <div className="rw-rule__tags">
                          <DutyPill tone={t.enabled === false ? "danger" : "ok"}>
                            {t.enabled === false ? "已停用" : "启用"}
                          </DutyPill>
                          <DutyPill tone="muted">{t.code}</DutyPill>
                          <DutyPill>
                            {SEVERITY_LABEL[t.severity_default] || t.severity_default || "一般"}
                          </DutyPill>
                          {t.is_builtin ? <DutyPill tone="muted">内置</DutyPill> : null}
                        </div>
                      </div>
                      <div className="rw-rule__actions">
                        <button type="button" className="ghost" onClick={() => startEditType(t)}>
                          编辑
                        </button>
                        <button
                          type="button"
                          className="ghost"
                          onClick={() =>
                            wrap(async () => {
                              await api.patchRuleCheckType(t.id, { enabled: !t.enabled });
                              setMsg(t.enabled ? `已停用「${t.label}」` : `已启用「${t.label}」`);
                              await refreshImprove();
                            })
                          }
                        >
                          {t.enabled === false ? "启用" : "停用"}
                        </button>
                        <button
                          type="button"
                          className="ghost"
                          onClick={() =>
                            wrap(async () => {
                              if (!window.confirm(`确定删除问题类型「${t.label}」？`)) return;
                              await api.deleteRuleCheckType(t.id);
                              setMsg(`已删除「${t.label}」`);
                              if (editingTypeId === t.id) resetTypeEditor();
                              await refreshImprove();
                            })
                          }
                        >
                          删除
                        </button>
                      </div>
                    </header>
                    <p className="rw-rule__intent">{t.hint || "（无说明）"}</p>
                    <p className="rw-meta-line">排序 {t.sort_order ?? 100}</p>
                  </article>
                ))}
              </div>
            )}
          </DutyPanel>

          <aside className="card du-side rw-side">
            <div className="od-kicker">{editingTypeId ? "编辑" : "新增"}</div>
            <h3>{editingTypeId ? "编辑问题类型" : "新增问题类型"}</h3>
            <p className="lead">编码创建后不可改；名称、说明、严重度可随时改。</p>
            <label>
              编码
              <input
                value={typeForm.code}
                disabled={!!editingTypeId}
                onChange={(e) => setTypeForm((p) => ({ ...p, code: e.target.value }))}
                placeholder="英文，如 delay_handoff"
              />
            </label>
            <label>
              名称
              <input
                value={typeForm.label}
                onChange={(e) => setTypeForm((p) => ({ ...p, label: e.target.value }))}
                placeholder="中文名，如 交接延误"
              />
            </label>
            <label>
              说明
              <input
                value={typeForm.hint}
                onChange={(e) => setTypeForm((p) => ({ ...p, hint: e.target.value }))}
                placeholder="一句话解释这类问题"
              />
            </label>
            <label>
              默认严重度
              <select
                value={typeForm.severity_default}
                onChange={(e) => setTypeForm((p) => ({ ...p, severity_default: e.target.value }))}
              >
                <option value="minor">一般</option>
                <option value="major">较重</option>
              </select>
            </label>
            <label>
              排序
              <input
                type="number"
                value={typeForm.sort_order}
                onChange={(e) =>
                  setTypeForm((p) => ({ ...p, sort_order: Number(e.target.value) || 100 }))
                }
              />
            </label>
            <button
              type="button"
              className="primary"
              onClick={() =>
                wrap(async () => {
                  if (!typeForm.label.trim()) throw new Error("请填写名称");
                  if (editingTypeId) {
                    await api.patchRuleCheckType(editingTypeId, {
                      label: typeForm.label.trim(),
                      hint: typeForm.hint.trim(),
                      severity_default: typeForm.severity_default,
                      sort_order: Number(typeForm.sort_order) || 100,
                    });
                    setMsg("问题类型已更新");
                  } else {
                    if (!typeForm.code.trim()) throw new Error("请填写编码");
                    await api.createRuleCheckType({
                      code: typeForm.code.trim(),
                      label: typeForm.label.trim(),
                      hint: typeForm.hint.trim(),
                      severity_default: typeForm.severity_default,
                      sort_order: Number(typeForm.sort_order) || 100,
                      enabled: true,
                    });
                    setMsg("问题类型已创建");
                  }
                  resetTypeEditor();
                  await refreshImprove();
                })
              }
            >
              {editingTypeId ? "保存修改" : "创建"}
            </button>
            {editingTypeId ? (
              <button type="button" className="ghost" onClick={resetTypeEditor}>
                取消编辑
              </button>
            ) : null}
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
                  onChange={(e) => setInboxDeptFilter(e.target.value)}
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
                  title={`将当前列表 ${visiblePendingSugs.length} 条接受生效`}
                  onClick={() => wrap(() => batchDecideVisiblePending("accept"))}
                >
                  批量生效（{visiblePendingSugs.length}）
                </button>
                <button
                  type="button"
                  className="ghost"
                  disabled={visiblePendingSugs.length === 0}
                  title={`将当前列表 ${visiblePendingSugs.length} 条拒绝`}
                  onClick={() => wrap(() => batchDecideVisiblePending("reject"))}
                >
                  批量拒绝（{visiblePendingSugs.length}）
                </button>
              </div>
            </div>
            {!pendingSugs.length ? (
              <DutyEmpty title="待审队列是空的">
                <p>
                  知识库抽取、工作台驳回/改判、以及「手工维护」提交的草稿会进这里。接受后才正式生效。
                </p>
              </DutyEmpty>
            ) : !visiblePendingSugs.length ? (
              <DutyEmpty title="该组织下没有待审规则">
                <p>换一个组织节点，或取消「按组织」筛选。</p>
              </DutyEmpty>
            ) : (
              <div className="rw-rule-list">
                {visiblePendingSugs.map((s) => {
                  const d = s.definition || {};
                  const src = sourceSummary(s, { isSuggestion: true });
                  const title =
                    (s.name && !String(s.name).startsWith("文档抽取") ? s.name : "") ||
                    d.intent?.slice(0, 36) ||
                    `${typeLabel(s.check_type)}草稿`;
                  return (
                    <RuleCard
                      key={s.id}
                      title={title}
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
                                setMsg(`已接受并生效：${title}`);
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
            <p className="lead">
              填写后进入「待审队列」，接受后才正式生效；列表与处理都在待审队列里，这里只负责新建。
            </p>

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

            <label>
              问题类型
              <select
                value={manualForm.check_type}
                onChange={(e) => setManualField("check_type", e.target.value)}
              >
                {enabledTypes.map((c) => (
                  <option key={c.code} value={c.code}>
                    {c.label}
                    {c.hint ? ` — ${c.hint}` : ""}
                  </option>
                ))}
              </select>
            </label>
            {typeHint(manualForm.check_type) ? (
              <p className="rw-field-tip">{typeHint(manualForm.check_type)}</p>
            ) : null}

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
            <p className="lead">
              扫描当前组织关联的知识库文档，按条/枚举切分，识别应当与不得；去重后只进入待审队列，不会直接生效。
            </p>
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
            <p className="lead">
              只用来补齐组织、生成规则草稿进待审；不会写入材料库。要审的职责文件请到「审核」页上传。
            </p>
            <label className="od-check">
              <input
                type="checkbox"
                checked={powerExtractRules}
                onChange={(e) => setPowerExtractRules(e.target.checked)}
              />
              生成覆盖/重叠规则草稿（待审，不直接启用）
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
                      });
                      if (typeof refreshOrg === "function") await refreshOrg(sceneCode);
                      await refreshImprove();
                      const orgCreated = r?.org?.created ?? 0;
                      const parents = r?.parse?.parent_count ?? 0;
                      const pending = r?.rules?.pending ?? 0;
                      setMsg(
                        `权责清单已导入：新建/补齐组织 ${orgCreated} 个节点，解析主项 ${parents} 条` +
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
