import React, { useEffect, useMemo, useState } from "react";

const CATEGORIES = [
  { id: "", label: "全部" },
  { id: "overlap", label: "抢着管" },
  { id: "conflict", label: "说法打架" },
  { id: "suspended", label: "悬空" },
  { id: "vague", label: "写不清" },
  { id: "broken_handoff", label: "上下游断开" },
  { id: "omission", label: "框架遗漏" },
  { id: "hard_to_assign", label: "难落责" },
];

const SAMPLE_ORG = "docs/samples/army-military-region/org/organization-directory.csv";
const SAMPLE_DUTIES = "docs/samples/army-military-region/ground-truth/all-duties.csv";
const CTX_KEY = "duty-audit-context";
const PAGES = new Set(["scenes", "batches", "workbench", "reports", "assign"]);

function readPage(propPage) {
  if (propPage && PAGES.has(propPage)) return propPage;
  try {
    const q = new URLSearchParams(window.location.search).get("page");
    if (q && PAGES.has(q)) return q;
  } catch {
    /* ignore */
  }
  return "workbench";
}

function loadCtx() {
  try {
    return JSON.parse(localStorage.getItem(CTX_KEY) || "{}") || {};
  } catch {
    return {};
  }
}

function saveCtx(patch) {
  const next = { ...loadCtx(), ...patch };
  localStorage.setItem(CTX_KEY, JSON.stringify(next));
  return next;
}

function pageTitle(page) {
  return (
    {
      scenes: "组织名录",
      batches: "批次与入库",
      workbench: "审核工作台",
      reports: "报告中心",
      assign: "难落责查询",
    }[page] || "职责审核"
  );
}

function ContextBar({ page, scenes, sceneCode, setSceneCode, batches, batchId, setBatchId, batch }) {
  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <div className="actions" style={{ alignItems: "center", flexWrap: "wrap" }}>
        <strong style={{ minWidth: 88 }}>{pageTitle(page)}</strong>
        <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "0.9rem" }}>
          <span style={{ color: "var(--muted)" }}>当前组织</span>
          <select value={sceneCode} onChange={(e) => setSceneCode(e.target.value)}>
            {!scenes.some((s) => s.code === sceneCode) && <option value={sceneCode}>{sceneCode}</option>}
            {scenes.map((s) => (
              <option key={s.code} value={s.code}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
        {page !== "scenes" && (
          <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "0.9rem" }}>
            <span style={{ color: "var(--muted)" }}>当前批次</span>
            <select
              value={batchId || ""}
              onChange={(e) => setBatchId(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">未选择</option>
              {batches.map((b) => (
                <option key={b.id} value={b.id}>
                  #{b.id} {b.name} · {b.status}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {batch && page !== "scenes" && (
        <p className="lead" style={{ marginTop: 10, marginBottom: 0 }}>
          状态 {batch.status} · 已入库 {batch.item_count} 条 · 待确认 {batch.pending_confirm} · 对照框架{" "}
          {batch.framework_mounted ? batch.framework_version : "未挂载（仅清单互核）"}
        </p>
      )}
    </div>
  );
}

export default function DutyAuditPanel({ api, wrap, setMsg, page: pageProp }) {
  const page = useMemo(() => readPage(pageProp), [pageProp]);
  const initial = loadCtx();
  const [scenes, setScenes] = useState([]);
  const [sceneCode, setSceneCodeState] = useState(initial.sceneCode || "army-military-region");
  const [depts, setDepts] = useState([]);
  const [batches, setBatches] = useState([]);
  const [batchId, setBatchIdState] = useState(initial.batchId || null);
  const [batch, setBatch] = useState(null);
  const [findings, setFindings] = useState([]);
  const [category, setCategory] = useState("");
  const [selected, setSelected] = useState(null);
  const [report, setReport] = useState("");
  const [pending, setPending] = useState([]);
  const [assignKw, setAssignKw] = useState("年度军事训练");
  const [assignResult, setAssignResult] = useState(null);
  const [proposals, setProposals] = useState([]);
  const [pipelineInfo, setPipelineInfo] = useState(null);
  const [severityFilter, setSeverityFilter] = useState("");
  const [decisionNote, setDecisionNote] = useState("");
  const [editingItem, setEditingItem] = useState(null);
  const [materials, setMaterials] = useState([]);
  const [diffView, setDiffView] = useState(null);
  const [assignee, setAssignee] = useState("reviewer");
  const [returnNote, setReturnNote] = useState("");
  const [evidenceFocus, setEvidenceFocus] = useState(null);
  const [impact, setImpact] = useState(null);

  function setSceneCode(code) {
    setSceneCodeState(code);
    saveCtx({ sceneCode: code });
  }

  function setBatchId(id) {
    setBatchIdState(id);
    saveCtx({ batchId: id });
  }

  async function refreshScenes() {
    const list = await api.listScenes();
    setScenes(list || []);
    if (list?.length && !list.some((s) => s.code === sceneCode)) {
      setSceneCode(list[0].code);
    }
  }

  async function refreshBatches(code = sceneCode) {
    if (!code) return;
    const list = (await api.listBatches(code)) || [];
    setBatches(list);
    setBatchIdState((prev) => {
      if (prev && list.some((b) => b.id === prev)) {
        saveCtx({ batchId: prev });
        return prev;
      }
      if (!list.length) {
        return prev;
      }
      const next = list[0].id;
      saveCtx({ batchId: next });
      return next;
    });
  }

  async function loadBatch(id = batchId) {
    if (!id) {
      setBatch(null);
      setFindings([]);
      setPending([]);
      setReport("");
      setMaterials([]);
      setPipelineInfo(null);
      return;
    }
    setBatch(await api.getBatch(id));
    setFindings(await api.findings(id, category || undefined));
    setPending(await api.pendingItems(id));
    setMaterials(await api.materials(id).catch(() => []));
    try {
      setPipelineInfo(await api.pipeline(id));
    } catch {
      setPipelineInfo(null);
    }
  }

  useEffect(() => {
    wrap(async () => {
      await refreshScenes();
      try {
        setDepts(await api.departments(sceneCode));
      } catch {
        setDepts([]);
      }
      await refreshBatches(sceneCode);
      setProposals(await api.frameworkProposals(sceneCode).catch(() => []));
    });
  }, [sceneCode]);

  useEffect(() => {
    if (page === "scenes") return;
    wrap(() => loadBatch(batchId));
  }, [batchId, category, page]);

  const canRun = Boolean(batchId && batch && (batch.item_count || 0) > 0);

  return (
    <div>
      <ContextBar
        page={page}
        scenes={scenes}
        sceneCode={sceneCode}
        setSceneCode={setSceneCode}
        batches={batches}
        batchId={batchId}
        setBatchId={setBatchId}
        batch={batch}
      />

      {page === "scenes" && (
        <div className="card">
          <h2>组织名录</h2>
          <p className="lead">
            这里维护「当前组织有哪些部门」。后面各部门交上来的职责清单，部门名都要对到这张表上，对不上会进待确认。
          </p>

          <h3 style={{ marginTop: 8 }}>本组织部门（{depts.length}）</h3>
          {depts.length === 0 ? (
            <div className="hit-item" style={{ borderLeft: "3px solid var(--warn)" }}>
              <strong>还没有部门名录</strong>
              <div>正式环境应由管理员导入本单位组织名录。若要先走通流程，可用下方内置样例。</div>
            </div>
          ) : (
            <ul style={{ margin: "8px 0 0", paddingLeft: 18, lineHeight: 1.8, fontSize: "0.95rem" }}>
              {depts.map((d) => (
                <li key={d.id || d.code || d.name}>{d.name}</li>
              ))}
            </ul>
          )}

          <details style={{ marginTop: 18 }}>
            <summary style={{ cursor: "pointer", fontWeight: 600 }}>首次试用：导入内置样例组织</summary>
            <p className="lead" style={{ marginTop: 8 }}>
              会创建「示例·某陆军军区」场景，并写入样例部门（参谋部、政治工作部等）。只用于试用联审，不是正式主数据。
            </p>
            <div className="actions">
              <button
                className="ghost"
                onClick={() =>
                  wrap(async () => {
                    await api.createScene({
                      code: "army-military-region",
                      name: "示例·某陆军军区",
                      framework_mounted: false,
                    });
                    await api.importOrg("army-military-region", SAMPLE_ORG);
                    setSceneCode("army-military-region");
                    setDepts(await api.departments("army-military-region"));
                    await refreshScenes();
                    setMsg("已导入样例组织名录，可继续到「批次与入库」");
                  })
                }
              >
                导入陆军军区样例名录
              </button>
            </div>
          </details>

          <h3 style={{ marginTop: 24 }}>对照框架变更建议</h3>
          <p className="lead">
            对照框架是可选增强：有则多查一层覆盖，没有也能做各部门清单互核。建议需人工确认后才生效。
          </p>
          <div className="actions">
            <button
              className="ghost"
              disabled={!batchId}
              onClick={() =>
                wrap(async () => {
                  const r = await api.proposeFrameworkFromBatch(sceneCode, batchId);
                  setProposals(await api.frameworkProposals(sceneCode));
                  setMsg(`根据当前批次提出 ${r.count} 条框架建议`);
                })
              }
            >
              根据当前批次生成建议
            </button>
            <button
              className="ghost"
              onClick={() =>
                wrap(async () => {
                  const r = await api.proposeFrameworkFromKb(sceneCode);
                  setProposals(await api.frameworkProposals(sceneCode));
                  setMsg(`根据知识库提出 ${r.count} 条框架建议`);
                })
              }
            >
              根据知识库生成建议
            </button>
          </div>
          {proposals.length === 0 && <p className="lead">暂无待审建议</p>}
          {proposals.map((p) => (
            <div key={p.id} className="doc-item">
              <strong>
                #{p.id} {p.proposal_type}
              </strong>
              <div style={{ fontSize: "0.85rem" }}>{JSON.stringify(p.payload)}</div>
              <div className="actions">
                <button
                  className="primary"
                  onClick={() =>
                    wrap(async () => {
                      await api.resolveFrameworkProposal(p.id, true);
                      setProposals(await api.frameworkProposals(sceneCode));
                      setMsg("已确认生效");
                    })
                  }
                >
                  确认生效
                </button>
                <button
                  className="danger"
                  onClick={() =>
                    wrap(async () => {
                      await api.resolveFrameworkProposal(p.id, false, "不采纳");
                      setProposals(await api.frameworkProposals(sceneCode));
                    })
                  }
                >
                  驳回
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {page === "batches" && (
        <div className="card">
          <h2>批次与入库</h2>
          <p className="lead">先建联审批次，再把各部门职责材料入库。空批次不能联审。</p>
          <div className="actions">
            <button
              className="primary"
              onClick={() =>
                wrap(async () => {
                  const b = await api.createBatch(sceneCode, `联审-${new Date().toLocaleString()}`);
                  setBatchId(b.id);
                  await refreshBatches();
                  setMsg(`已创建批次 #${b.id}，请继续入库`);
                })
              }
            >
              新建批次
            </button>
          </div>

          {!batchId && <p className="lead">还没有批次，先新建一个。</p>}

          {batch && (batch.item_count || 0) === 0 && (
            <div className="hit-item" style={{ borderLeft: "3px solid var(--warn)", marginTop: 12 }}>
              <strong>下一步：导入各部门职责材料</strong>
              <div>当前批次还是空的。请上传各部门职责清单，再去「审核工作台」做交叉联审。</div>
            </div>
          )}

          {batch && (batch.item_count || 0) > 0 && (
            <div className="hit-item" style={{ borderLeft: "3px solid var(--accent)", marginTop: 12 }}>
              <strong>已入库 {batch.item_count} 条</strong>
              <div>
                待确认 {batch.pending_confirm || 0} 条。可到「审核工作台」跑交叉联审
                {(batch.pending_confirm || 0) > 0 ? "（建议先处理待确认拆条）" : ""}。
              </div>
            </div>
          )}

          <div className="actions" style={{ marginTop: 14 }}>
            <label
              className="primary"
              style={{
                padding: "8px 12px",
                cursor: batchId ? "pointer" : "not-allowed",
                opacity: batchId ? 1 : 0.5,
              }}
            >
              上传职责清单文件
              <input
                type="file"
                hidden
                disabled={!batchId}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (!f) return;
                  wrap(async () => {
                    const r = await api.ingestFile(batchId, f);
                    setMsg(`已入库 ${r.item_count} 条，待确认 ${r.pending_confirm}`);
                    await loadBatch(batchId);
                    await refreshBatches();
                  });
                }}
              />
            </label>
          </div>

          <details style={{ marginTop: 16 }}>
            <summary style={{ cursor: "pointer", fontWeight: 600 }}>首次试用：导入内置样例职责清单</summary>
            <p className="lead" style={{ marginTop: 8 }}>
              写入陆军军区样例职责条目，方便不带真实材料时先跑通联审。正式审核请上传本单位文件。
            </p>
            <div className="actions">
              <button
                className="ghost"
                disabled={!batchId}
                onClick={() =>
                  wrap(async () => {
                    const r = await api.ingestCsv(batchId, SAMPLE_DUTIES);
                    setMsg(`样例职责已入库 ${r.item_count} 条`);
                    await loadBatch(batchId);
                    await refreshBatches();
                  })
                }
              >
                导入样例职责清单
              </button>
            </div>
          </details>

          {pending.length > 0 && (
            <div style={{ marginTop: 14 }}>
              <h3>待确认拆条（{pending.length}）</h3>
              {pending.slice(0, 12).map((p) => (
                <div key={p.id} className="doc-item">
                  <strong>
                    {p.department_name} · {p.matter_title || "（无标题）"}
                  </strong>
                  <button className="ghost" onClick={() => setEvidenceFocus(p)}>
                    出处 {p.source_ref}
                  </button>
                  <button className="primary" onClick={() => setEditingItem({ ...p })}>
                    编辑
                  </button>
                </div>
              ))}
            </div>
          )}

          {editingItem && (
            <div className="card" style={{ marginTop: 10 }}>
              <h3>编辑职责条目 #{editingItem.id}</h3>
              {["department_name", "matter_title", "duty_text", "role"].map((k) => (
                <div key={k} style={{ marginBottom: 6 }}>
                  <div className="cite">{k}</div>
                  <input
                    style={{ width: "100%" }}
                    value={editingItem[k] || ""}
                    onChange={(e) => setEditingItem({ ...editingItem, [k]: e.target.value })}
                  />
                </div>
              ))}
              <div className="actions">
                <button
                  className="primary"
                  onClick={() =>
                    wrap(async () => {
                      await api.patchDutyItem(editingItem.id, {
                        department_name: editingItem.department_name,
                        matter_title: editingItem.matter_title,
                        duty_text: editingItem.duty_text,
                        role: editingItem.role,
                      });
                      await api.confirmDutyItem(editingItem.id);
                      setEditingItem(null);
                      setMsg("已确认出队");
                      await loadBatch(batchId);
                    })
                  }
                >
                  保存并确认
                </button>
                <button className="ghost" onClick={() => setEditingItem(null)}>
                  取消
                </button>
              </div>
            </div>
          )}

          {materials.length > 0 && (
            <div style={{ marginTop: 14 }}>
              <h3>材料版本</h3>
              {materials.map((m) => (
                <div key={m.id} className="doc-item">
                  <strong>
                    {m.filename} · v{m.version} · {m.department_name || "未挂部门"}
                  </strong>
                  {m.version > 1 && (
                    <button
                      className="ghost"
                      onClick={() =>
                        wrap(async () => {
                          setDiffView(await api.materialDiff(m.id, m.version - 1, m.version));
                        })
                      }
                    >
                      对比 v{m.version - 1}→v{m.version}
                    </button>
                  )}
                </div>
              ))}
              {diffView && (
                <pre style={{ fontSize: "0.75rem", whiteSpace: "pre-wrap" }}>
                  {JSON.stringify(diffView.diff?.summary || diffView, null, 2)}
                </pre>
              )}
            </div>
          )}

          {evidenceFocus && (
            <div className="card" style={{ marginTop: 10, borderColor: "var(--accent)" }}>
              <h3>出处定位</h3>
              <p className="lead">{evidenceFocus.source_ref || evidenceFocus.matter}</p>
              <div>{evidenceFocus.text || evidenceFocus.duty_text || JSON.stringify(evidenceFocus)}</div>
              <button className="ghost" onClick={() => setEvidenceFocus(null)}>
                关闭
              </button>
            </div>
          )}
        </div>
      )}

      {page === "workbench" && (
        <div className="workbench two">
          <div>
            <div className="card" style={{ marginBottom: 14 }}>
              <h2>审核工作台</h2>
              <p className="lead">对当前批次跑互核，再按红/黄问题做人审。机器只提问、不定权。</p>
              {!batchId && <p className="lead">请先在「批次与入库」选择或新建批次。</p>}
              {batchId && !canRun && (
                <div className="hit-item" style={{ borderLeft: "3px solid var(--warn)" }}>
                  <strong>还不能联审</strong>
                  <div>当前批次没有职责条目。请先到「批次与入库」上传各部门职责清单。</div>
                </div>
              )}
              <div className="actions" style={{ marginTop: 10 }}>
                <button
                  className="primary"
                  disabled={!canRun}
                  onClick={() =>
                    wrap(async () => {
                      const r = await api.runBatch(batchId);
                      const sev = r.severity || {};
                      setMsg(
                        `多策略联审完成：${r.finding_count} 条（红 ${sev.red || 0} / 黄 ${sev.yellow || 0}）`
                      );
                      await loadBatch(batchId);
                      await refreshBatches();
                    })
                  }
                >
                  多策略联审
                </button>
                <button
                  className="ghost"
                  disabled={!batchId}
                  onClick={() =>
                    wrap(async () => {
                      await api.assignBatch(batchId, assignee);
                      setMsg(`已分派给 ${assignee}`);
                      await refreshBatches();
                    })
                  }
                >
                  分派
                </button>
                <input value={assignee} onChange={(e) => setAssignee(e.target.value)} placeholder="分派给" />
              </div>
              <div className="actions" style={{ marginTop: 8 }}>
                <input
                  style={{ flex: 1 }}
                  value={returnNote}
                  onChange={(e) => setReturnNote(e.target.value)}
                  placeholder="退回改稿说明"
                />
                <button
                  className="danger"
                  disabled={!batchId}
                  onClick={() =>
                    wrap(async () => {
                      await api.returnBatch(batchId, returnNote || "请按审核意见改稿后再传");
                      setMsg("已退回改稿");
                      await refreshBatches();
                    })
                  }
                >
                  退回改稿
                </button>
                <button
                  className="ghost"
                  disabled={!batchId}
                  onClick={() => wrap(async () => setImpact(await api.changeImpact(batchId, assignKw)))}
                >
                  变更影响
                </button>
              </div>
              {pipelineInfo && (
                <div style={{ marginTop: 10, fontSize: "0.82rem", color: "var(--muted)" }}>
                  <div>编排工具：{(pipelineInfo.tools || []).map((t) => t.name).join(" → ")}</div>
                  {(pipelineInfo.pipeline_trace || []).length > 0 && (
                    <div style={{ marginTop: 4 }}>
                      轨迹：
                      {(pipelineInfo.pipeline_trace || []).map((s) => s.stage).join(" → ")}
                    </div>
                  )}
                  {pipelineInfo.precheck?.ready === false && (
                    <div style={{ color: "var(--danger)", marginTop: 4 }}>预检未通过，请先处理入库问题</div>
                  )}
                </div>
              )}
              {impact && (
                <div className="hit-item">
                  <strong>影响部门：{(impact.departments || []).join("、")}</strong>
                  <div>{impact.hint}</div>
                  <div className="cite">关联问题 {(impact.related_findings || []).length} 条</div>
                </div>
              )}
            </div>
          </div>

          <div>
            <div className="card">
              <h3>问题列表（红/黄分档 · 多通道证据）</h3>
              <div className="actions">
                {CATEGORIES.map((c) => (
                  <button
                    key={c.id || "all"}
                    className={category === c.id ? "primary" : "ghost"}
                    onClick={() => setCategory(c.id)}
                  >
                    {c.label}
                  </button>
                ))}
                <button
                  className={severityFilter === "red" ? "danger" : "ghost"}
                  onClick={() => setSeverityFilter(severityFilter === "red" ? "" : "red")}
                >
                  仅红
                </button>
                <button
                  className={severityFilter === "yellow" ? "warn" : "ghost"}
                  onClick={() => setSeverityFilter(severityFilter === "yellow" ? "" : "yellow")}
                >
                  仅黄
                </button>
              </div>
              <table style={{ marginTop: 10 }}>
                <thead>
                  <tr>
                    <th>档</th>
                    <th>类别</th>
                    <th>事项</th>
                    <th>通道</th>
                    <th>把握</th>
                    <th>人审</th>
                  </tr>
                </thead>
                <tbody>
                  {findings
                    .filter((f) => !severityFilter || f.severity === severityFilter)
                    .map((f) => (
                      <tr
                        key={f.id}
                        style={{ cursor: "pointer", background: selected?.id === f.id ? "#e5f0eb" : undefined }}
                        onClick={() => setSelected(f)}
                      >
                        <td>
                          <span className={`status ${f.severity === "red" ? "pending" : f.human_status}`}>
                            {f.severity || "yellow"}
                          </span>
                        </td>
                        <td>{f.category}</td>
                        <td>
                          {f.matter}
                          {f.conflict_type ? (
                            <div style={{ fontSize: "0.75rem", color: "var(--muted)" }}>{f.conflict_type}</div>
                          ) : null}
                          {f.needs_human ? (
                            <div style={{ fontSize: "0.75rem", color: "var(--warn)" }}>须人审</div>
                          ) : null}
                        </td>
                        <td style={{ fontSize: "0.75rem" }}>{(f.channels || []).join("+")}</td>
                        <td>{f.confidence}</td>
                        <td>
                          <span className={`status ${f.human_status}`}>{f.human_status}</span>
                        </td>
                      </tr>
                    ))}
                </tbody>
              </table>
              {findings.length === 0 && (
                <p className="lead">暂无问题。入库后点「多策略联审」生成红/黄问题。</p>
              )}
              {selected && (
                <div style={{ marginTop: 12 }}>
                  <p className="lead">{selected.summary}</p>
                  <div style={{ fontSize: "0.85rem" }}>部门：{(selected.departments || []).join("、")}</div>
                  {selected.review_hint && (
                    <div className="hit-item" style={{ borderLeft: "3px solid var(--accent)" }}>
                      <strong>复核建议</strong>
                      <div>{selected.review_hint}</div>
                    </div>
                  )}
                  {selected.llm_suggestion && (
                    <div className="hit-item">
                      <strong>改写/难例说明（不定权）</strong>
                      <div>{selected.llm_suggestion}</div>
                    </div>
                  )}
                  {(selected.strategy_trace || []).length > 0 && (
                    <div style={{ marginTop: 8, fontSize: "0.8rem", color: "var(--muted)" }}>
                      策略轨迹：
                      {(selected.strategy_trace || [])
                        .map((s) => `${s.channel}/${s.strategy}(${s.confidence})`)
                        .join(" · ")}
                    </div>
                  )}
                  {(selected.evidence || []).map((ev, i) => (
                    <div key={i} className="hit-item">
                      {ev.knowledge_hits ? (
                        <div>知识库补充（非裁判）</div>
                      ) : (
                        <>
                          <strong>
                            {ev.from_channel ? `[${ev.from_channel}] ` : ""}
                            {ev.department} · {ev.role}
                          </strong>
                          <div>{ev.text}</div>
                          <div className="cite">{ev.source_ref}</div>
                        </>
                      )}
                    </div>
                  ))}
                  <input
                    style={{ width: "100%", marginTop: 8 }}
                    placeholder="人审理由（改判必填）"
                    value={decisionNote}
                    onChange={(e) => setDecisionNote(e.target.value)}
                  />
                  <div className="actions" style={{ marginTop: 8 }}>
                    <button
                      className="primary"
                      onClick={() =>
                        wrap(async () => {
                          await api.decide(selected.id, "accepted", decisionNote || "采纳");
                          setMsg("已采纳（绿档）");
                          setDecisionNote("");
                          await loadBatch(batchId);
                          setSelected(null);
                        })
                      }
                    >
                      采纳
                    </button>
                    <button
                      className="danger"
                      onClick={() =>
                        wrap(async () => {
                          await api.decide(selected.id, "rejected", decisionNote || "误报");
                          setMsg("已标为不采纳");
                          setDecisionNote("");
                          await loadBatch(batchId);
                          setSelected(null);
                        })
                      }
                    >
                      不采纳
                    </button>
                    <button
                      className="warn"
                      onClick={() =>
                        wrap(async () => {
                          if (!decisionNote.trim()) throw new Error("改判请填写理由");
                          await api.decide(selected.id, "revised", decisionNote);
                          setMsg("已改判");
                          setDecisionNote("");
                          await loadBatch(batchId);
                        })
                      }
                    >
                      改判
                    </button>
                    <button
                      className="ghost"
                      onClick={() =>
                        wrap(async () => {
                          await api.decide(selected.id, "exception", decisionNote || "确认例外");
                          setMsg("已确认例外（绿档）");
                          setDecisionNote("");
                          await loadBatch(batchId);
                          setSelected(null);
                        })
                      }
                    >
                      确认例外
                    </button>
                  </div>
                  {(selected.evidence || [])
                    .filter((ev) => ev.source_ref)
                    .map((ev, i) => (
                      <button
                        key={`src-${i}`}
                        className="ghost"
                        style={{ display: "block", marginTop: 4 }}
                        onClick={() => setEvidenceFocus(ev)}
                      >
                        点回证据出处：{ev.source_ref}
                      </button>
                    ))}
                </div>
              )}
              {evidenceFocus && (
                <div className="card" style={{ marginTop: 10, borderColor: "var(--accent)" }}>
                  <h3>出处定位</h3>
                  <p className="lead">{evidenceFocus.source_ref || evidenceFocus.matter}</p>
                  <div>{evidenceFocus.text || evidenceFocus.duty_text || JSON.stringify(evidenceFocus)}</div>
                  <div className="cite">
                    {evidenceFocus.department || evidenceFocus.department_name} · {evidenceFocus.role}
                  </div>
                  <button className="ghost" onClick={() => setEvidenceFocus(null)}>
                    关闭
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {page === "reports" && (
        <div className="card">
          <h2>报告中心</h2>
          <p className="lead">内部审核报告可导出；封面/页眉须标明仅内部使用，不进正式发文。</p>
          {!batchId && <p className="lead">请先选择联审批次。</p>}
          <div className="actions">
            <button
              className="ghost"
              disabled={!batchId}
              onClick={() =>
                wrap(async () => {
                  const r = await api.reportMd(batchId);
                  setReport(r.markdown || "");
                  setMsg("已生成内部报告");
                })
              }
            >
              生成报告
            </button>
            <button
              className="ghost"
              disabled={!batchId}
              onClick={() =>
                wrap(async () => {
                  await api.downloadReportDocx(batchId);
                  setMsg("已导出 Word（页眉含仅内部使用）");
                })
              }
            >
              导出 Word
            </button>
            <button
              className="primary"
              disabled={!batchId}
              onClick={() =>
                wrap(async () => {
                  await api.finalizeBatch(batchId);
                  setMsg("批次已定稿");
                  await refreshBatches();
                  await loadBatch(batchId);
                })
              }
            >
              定稿
            </button>
          </div>
          {report && (
            <pre
              style={{
                whiteSpace: "pre-wrap",
                fontSize: "0.82rem",
                background: "#fff",
                border: "1px solid var(--line)",
                padding: 12,
                borderRadius: 8,
                maxHeight: 520,
                overflow: "auto",
                marginTop: 12,
              }}
            >
              {report}
            </pre>
          )}
        </div>
      )}

      {page === "assign" && (
        <div className="card">
          <h2>难落责查询</h2>
          <p className="lead">给定一件事，看当前批次里谁主责、谁配合；找不到唯一主责会标成难落责。</p>
          {!batchId && <p className="lead">请先选择联审批次。</p>}
          <div className="actions">
            <input style={{ flex: 1 }} value={assignKw} onChange={(e) => setAssignKw(e.target.value)} />
            <button
              className="primary"
              disabled={!batchId}
              onClick={() =>
                wrap(async () => {
                  setAssignResult(await api.assignQuery(batchId, assignKw));
                })
              }
            >
              查询
            </button>
          </div>
          {assignResult && (
            <div style={{ marginTop: 12 }}>
              <p className="lead">
                {assignResult.status}：{assignResult.summary}
              </p>
              {(assignResult.items || []).map((it) => (
                <div key={it.id} className="hit-item">
                  <strong>
                    {it.department_name} · {it.role} · {it.matter_title}
                  </strong>
                  <button className="ghost" style={{ marginLeft: 8 }} onClick={() => setEvidenceFocus(it)}>
                    点回出处 {it.source_ref}
                  </button>
                </div>
              ))}
            </div>
          )}
          {evidenceFocus && (
            <div className="card" style={{ marginTop: 10, borderColor: "var(--accent)" }}>
              <h3>出处定位</h3>
              <p className="lead">{evidenceFocus.source_ref || evidenceFocus.matter}</p>
              <div>{evidenceFocus.text || evidenceFocus.duty_text || JSON.stringify(evidenceFocus)}</div>
              <button className="ghost" onClick={() => setEvidenceFocus(null)}>
                关闭
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
