import React, { useMemo, useState } from "react";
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
  { code: "hard_to_assign", label: "难落责", hint: "写了也分不清谁干", severity_default: "major" },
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

const SOURCE_LABEL = {
  knowledge_base: "知识库提取",
  feedback_flywheel: "审核反馈",
  manual: "人工新建",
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
  if (isSuggestion) {
    const entry = SOURCE_LABEL[ruleOrSug.source] || ruleOrSug.source || "未知";
    return { entry, quote: quoteFromRefs(ruleOrSug.source_refs) };
  }
  const prov = ruleOrSug.provenance || (ruleOrSug.definition || {}).provenance || {};
  const entry =
    SOURCE_LABEL[prov.entry] ||
    (ruleOrSug.created_by ? `人工（${ruleOrSug.created_by}）` : "人工新建");
  return { entry, quote: quoteFromRefs(prov.source_refs || []) };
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
        <span>
          {sourceEntry}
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
}) {
  const [tab, setTab] = useState("library");
  const [filter, setFilter] = useState("enabled");
  const [form, setForm] = useState(emptyForm);
  const [typeForm, setTypeForm] = useState(emptyTypeForm);
  const [editingTypeId, setEditingTypeId] = useState(null);
  const [proposeMatter, setProposeMatter] = useState("");
  const [proposeRef, setProposeRef] = useState("");
  const [proposeOwner, setProposeOwner] = useState("");
  const [selectedSug, setSelectedSug] = useState(null);
  const [rejectNote, setRejectNote] = useState("范围或表述不当");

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

  const visibleRules = useMemo(() => {
    const rows = rules || [];
    if (filter === "enabled") return rows.filter((r) => r.enabled);
    if (filter === "disabled") return rows.filter((r) => !r.enabled);
    return rows;
  }, [rules, filter]);

  const pendingSugs = useMemo(
    () => (suggestions || []).filter((s) => s.status === "pending"),
    [suggestions]
  );

  function setField(key, value) {
    setForm((prev) => ({ ...prev, [key]: value }));
  }

  function applyPreset(name) {
    const p = RULE_PRESETS.find((x) => x.name === name);
    if (!p) {
      setField("preset", "");
      return;
    }
    const hasType = enabledTypes.some((t) => t.code === p.check_type);
    setForm((prev) => ({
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

  function buildDefinition() {
    const look = form.look_for
      .split(/[,，、\n]/)
      .map((x) => x.trim())
      .filter(Boolean);
    const severity = typeSeverity(form.check_type);
    return {
      intent: form.intent.trim() || form.name.trim(),
      applies_when: ["材料出现相关职责表述时"],
      look_for: look.length ? look : ["主责", "配合"],
      ask_claims: [
        { id: "excerpt", q: "材料中是否出现相关表述？列出原文短句" },
        { id: "roles", q: "相关事项的主责/配合分别是谁？" },
      ],
      pass_example: form.pass_example.trim() || "",
      fail_example: form.fail_example.trim() || "",
      exceptions: [],
      decide: form.decide.trim() || `若违反「${form.name}」则记为${typeLabel(form.check_type)}`,
      severity,
      evidence_need: form.evidence_need.trim() || "必须引用职责原文短句",
      detectors:
        form.check_type === "vague"
          ? { vague_patterns: look.length ? look : ["有关", "相关"] }
          : form.check_type === "coverage"
            ? { coverage_matters: look.length ? look : [form.name] }
            : {},
      provenance: { entry: "manual", source_refs: [{ ref: "人工新建" }] },
    };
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
        desc="规则告诉审核「查什么、怎样算违规」。人工新建直接生效；知识库抽取、工作台驳回/改判会自动进待审。同名规则在下级自动覆盖上级。"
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
            ]}
          />
        }
      >
        <button type="button" className="ghost" onClick={() => wrap(() => refreshImprove())}>
          刷新
        </button>
      </DutyToolbar>

      {tab === "library" && (
        <div className="du-body has-side rw-layout">
          <DutyPanel className="du-stage">
            <div className="rw-toolbar">
              <DutySeg
                value={filter}
                onChange={setFilter}
                options={[
                  { id: "all", label: "全部" },
                  { id: "enabled", label: "生效" },
                  { id: "disabled", label: "已失效" },
                ]}
              />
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
              <select value={form.preset} onChange={(e) => applyPreset(e.target.value)}>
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
                    definition: buildDefinition(),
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
        <div className="du-body has-side rw-layout">
          <DutyPanel className="du-stage">
            {!pendingSugs.length ? (
              <DutyEmpty title="待审队列是空的">
                <p>知识库抽取、工作台驳回/改判会自动进这里；也可手工提交带出处的草稿。不会直接生效。</p>
              </DutyEmpty>
            ) : (
              <div className="rw-rule-list">
                {pendingSugs.map((s) => {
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

          <aside className="card du-side rw-side">
            <div className="od-kicker">抽取</div>
            <h3>从知识库抽取</h3>
            <p className="lead">按条/枚举切分，识别应当与不得，去重后只进待审。</p>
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
            <hr className="rw-hr" />
            <div className="od-kicker">手工草稿</div>
            <h3>带出处提出</h3>
            <label>
              事项
              <input value={proposeMatter} onChange={(e) => setProposeMatter(e.target.value)} />
            </label>
            <label>
              出处
              <input
                value={proposeRef}
                onChange={(e) => setProposeRef(e.target.value)}
                placeholder="如 制度§3.2 或文档名"
              />
            </label>
            <label>
              归属部门
              <select value={proposeOwner} onChange={(e) => setProposeOwner(e.target.value)}>
                <option value="">请选择</option>
                {nodes.map((n) => (
                  <option key={n.id} value={n.id}>
                    {n.name}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              className="ghost"
              onClick={() =>
                wrap(async () => {
                  if (!proposeMatter.trim()) throw new Error("请填写事项");
                  if (!proposeOwner) throw new Error("请选择归属部门");
                  const r = await api.proposeRuleSuggestions(sceneCode, {
                    matters: [proposeMatter],
                    source_refs: proposeRef.trim()
                      ? [{ ref: proposeRef.trim(), quote: proposeRef.trim() }]
                      : [],
                    scope_level: "department",
                    owner_dept_id: Number(proposeOwner),
                  });
                  const rows = r.suggestions || [];
                  const blocked = rows.find((x) => x.status === "failed_gate");
                  if (blocked) setMsg(`未过闸门：${blocked.reject_reason || "缺少出处或归属"}`);
                  else setMsg(`已提出 ${rows.length} 条待审草稿`);
                  await refreshImprove();
                })
              }
            >
              提交待审
            </button>
          </aside>
        </div>
      )}

    </DutyPage>
  );
}
