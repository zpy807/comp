import React, { useEffect, useState } from "react";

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

export default function DutyAuditPanel({ api, wrap, setMsg }) {
  const [scenes, setScenes] = useState([]);
  const [sceneCode, setSceneCode] = useState("army-military-region");
  const [depts, setDepts] = useState([]);
  const [batches, setBatches] = useState([]);
  const [batchId, setBatchId] = useState(null);
  const [batch, setBatch] = useState(null);
  const [findings, setFindings] = useState([]);
  const [category, setCategory] = useState("");
  const [selected, setSelected] = useState(null);
  const [report, setReport] = useState("");
  const [pending, setPending] = useState([]);
  const [assignKw, setAssignKw] = useState("年度军事训练");
  const [assignResult, setAssignResult] = useState(null);
  const [proposals, setProposals] = useState([]);
  const [csvPath, setCsvPath] = useState(SAMPLE_DUTIES);
  const [orgPath, setOrgPath] = useState(SAMPLE_ORG);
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

  async function refreshScenes() {
    const list = await api.listScenes();
    setScenes(list || []);
    if (list?.length && !list.some((s) => s.code === sceneCode)) {
      setSceneCode(list[0].code);
    }
  }

  async function refreshBatches(code = sceneCode) {
    if (!code) return;
    const list = await api.listBatches(code);
    setBatches(list || []);
    const id = batchId && list.some((b) => b.id === batchId) ? batchId : list[0]?.id || null;
    setBatchId(id);
  }

  async function loadBatch(id = batchId) {
    if (!id) {
      setBatch(null);
      setFindings([]);
      setPending([]);
      setReport("");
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
    wrap(() => loadBatch(batchId));
  }, [batchId, category]);

  return (
    <div className="workbench two">
      <div>
        <div className="card" style={{ marginBottom: 14 }}>
          <h2>职责审核</h2>
          <p className="lead">组织场景 → 联审批次 → 入库互核 → 人审 → 内部报告（机器不定权）</p>
          <div className="actions">
            <select value={sceneCode} onChange={(e) => setSceneCode(e.target.value)}>
              {!scenes.some((s) => s.code === sceneCode) && (
                <option value={sceneCode}>{sceneCode}</option>
              )}
              {scenes.map((s) => (
                <option key={s.code} value={s.code}>
                  {s.name} ({s.code})
                </option>
              ))}
            </select>
            <button
              className="primary"
              onClick={() =>
                wrap(async () => {
                  await api.createScene({
                    code: "army-military-region",
                    name: "示例·某陆军军区",
                    framework_mounted: false,
                  });
                  await api.importOrg("army-military-region", orgPath);
                  setSceneCode("army-military-region");
                  setDepts(await api.departments("army-military-region"));
                  await refreshScenes();
                  setMsg("已创建场景并导入名录");
                })
              }
            >
              初始化陆军样例场景
            </button>
          </div>
          <div className="actions" style={{ marginTop: 8 }}>
            <input style={{ flex: 1 }} value={orgPath} onChange={(e) => setOrgPath(e.target.value)} />
          </div>
          <div style={{ marginTop: 10, fontSize: "0.85rem", color: "var(--muted)" }}>
            部门 {depts.length} 个
            {depts.slice(0, 7).map((d) => d.name).join("、")}
            {depts.length > 7 ? "…" : ""}
          </div>
        </div>

        <div className="card" style={{ marginBottom: 14 }}>
          <h3>联审批次</h3>
          <div className="actions">
            <button
              className="primary"
              onClick={() =>
                wrap(async () => {
                  const b = await api.createBatch(sceneCode, `联审-${new Date().toLocaleString()}`);
                  setBatchId(b.id);
                  await refreshBatches();
                  setMsg(`已创建批次 #${b.id}`);
                })
              }
            >
              新建批次
            </button>
            <select
              value={batchId || ""}
              onChange={(e) => setBatchId(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">选择批次</option>
              {batches.map((b) => (
                <option key={b.id} value={b.id}>
                  #{b.id} {b.name} · {b.status}
                </option>
              ))}
            </select>
          </div>
          {batch && (
            <p className="lead" style={{ marginTop: 10 }}>
              状态 {batch.status} · 条目 {batch.item_count} · 待确认 {batch.pending_confirm} · 框架{" "}
              {batch.framework_mounted ? batch.framework_version : "未挂载"}
            </p>
          )}
          <div className="actions" style={{ marginTop: 8 }}>
            <input style={{ flex: 1 }} value={csvPath} onChange={(e) => setCsvPath(e.target.value)} />
            <button
              className="ghost"
              disabled={!batchId}
              onClick={() =>
                wrap(async () => {
                  const r = await api.ingestCsv(batchId, csvPath);
                  setMsg(`CSV 入库 ${r.item_count} 条`);
                  await loadBatch(batchId);
                  await refreshBatches();
                })
              }
            >
              CSV 入库
            </button>
            <label className="ghost" style={{ padding: "8px 12px", cursor: "pointer" }}>
              上传文件
              <input
                type="file"
                hidden
                disabled={!batchId}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (!f) return;
                  wrap(async () => {
                    const r = await api.ingestFile(batchId, f);
                    setMsg(`文件入库 ${r.item_count} 条，待确认 ${r.pending_confirm}`);
                    await loadBatch(batchId);
                  });
                }}
              />
            </label>
            <button
              className="primary"
              disabled={!batchId}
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
          </div>
          {pipelineInfo && (
            <div style={{ marginTop: 10, fontSize: "0.82rem", color: "var(--muted)" }}>
              <div>
                编排工具：{(pipelineInfo.tools || []).map((t) => t.name).join(" → ")}
              </div>
              {(pipelineInfo.pipeline_trace || []).length > 0 && (
                <div style={{ marginTop: 4 }}>
                  轨迹：
                  {(pipelineInfo.pipeline_trace || [])
                    .map((s) => s.stage)
                    .join(" → ")}
                </div>
              )}
              {pipelineInfo.precheck?.ready === false && (
                <div style={{ color: "var(--danger)", marginTop: 4 }}>预检未通过，请先处理入库问题</div>
              )}
            </div>
          )}
        </div>

        <div className="card">
          <h3>难落责查询 / 框架建议</h3>
          <div className="actions">
            <input style={{ flex: 1 }} value={assignKw} onChange={(e) => setAssignKw(e.target.value)} />
            <button
              className="ghost"
              disabled={!batchId}
              onClick={() =>
                wrap(async () => {
                  setAssignResult(await api.assignQuery(batchId, assignKw));
                })
              }
            >
              查询
            </button>
            <button
              className="warn"
              disabled={!batchId}
              onClick={() =>
                wrap(async () => {
                  const r = await api.proposeFrameworkFromBatch(sceneCode, batchId);
                  setProposals(await api.frameworkProposals(sceneCode));
                  setMsg(`提出框架建议 ${r.count} 条`);
                })
              }
            >
              从批次提框架建议
            </button>
            <button
              className="ghost"
              onClick={() =>
                wrap(async () => {
                  const r = await api.proposeFrameworkFromKb(sceneCode);
                  setProposals(await api.frameworkProposals(sceneCode));
                  setMsg(`从知识库提出建议 ${r.count} 条`);
                })
              }
            >
              从知识库提建议
            </button>
            <button
              className="ghost"
              disabled={!batchId}
              onClick={() =>
                wrap(async () => setImpact(await api.changeImpact(batchId, assignKw)))
              }
            >
              变更影响
            </button>
          </div>
          {assignResult && (
            <div>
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
          {impact && (
            <div className="hit-item">
              <strong>影响部门：{(impact.departments || []).join("、")}</strong>
              <div>{impact.hint}</div>
              <div className="cite">关联问题 {(impact.related_findings || []).length} 条</div>
            </div>
          )}
          <div className="actions" style={{ marginTop: 8 }}>
            <input value={assignee} onChange={(e) => setAssignee(e.target.value)} placeholder="分派给" />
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
            <input style={{ flex: 1 }} value={returnNote} onChange={(e) => setReturnNote(e.target.value)} placeholder="退回改稿说明" />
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
          </div>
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
                      setMsg("已采纳框架建议");
                    })
                  }
                >
                  采纳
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
                  拒绝
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>

      <div>
        <div className="card" style={{ marginBottom: 14 }}>
          <h3>问题工作台（红/黄分档 · 多通道证据）</h3>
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
          {selected && (
            <div style={{ marginTop: 12 }}>
              <p className="lead">{selected.summary}</p>
              <div style={{ fontSize: "0.85rem" }}>
                部门：{(selected.departments || []).join("、")}
              </div>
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
                  <button key={`src-${i}`} className="ghost" style={{ display: "block", marginTop: 4 }} onClick={() => setEvidenceFocus(ev)}>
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
          {pending.length > 0 && (
            <div style={{ marginTop: 14 }}>
              <h3>待确认拆条（{pending.length}）— 可改后确认出队</h3>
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
              <h3>材料版本差异</h3>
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
        </div>

        <div className="card">
          <h3>内部报告</h3>
          <div className="actions">
            <button
              className="ghost"
              disabled={!batchId}
              onClick={() =>
                wrap(async () => {
                  const r = await api.reportMd(batchId);
                  setReport(r.markdown || "");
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
                maxHeight: 420,
                overflow: "auto",
              }}
            >
              {report}
            </pre>
          )}
        </div>
      </div>
    </div>
  );
}
