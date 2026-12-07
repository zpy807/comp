import React, { useEffect, useMemo, useState } from "react";
import {
  CATEGORIES,
  CATEGORY_LABEL,
  EVIDENCE_CHANNEL_LABEL,
  SEVERITY_BAND,
  SOURCE_KIND_LABEL,
  DutyEmpty,
  DutyHero,
  DutyListCard,
  DutyPage,
  DutyPanel,
  DutyPill,
  DutySeg,
  DutyStatus,
  DutyToolbar,
  MarkdownReport,
  confidenceLabel,
  severityBandLabel,
  statusLabel,
} from "./dutyUi.jsx";
import { RulesWorkspace } from "./RulesWorkspace.jsx";

/** 列表展示：有归属或能开审的都出来；条目为 0 的也显示，方便排查上传 */
function listMaterials(materials) {
  return materials || [];
}

function canSelectMaterial(m) {
  return Boolean(m?.org_node_id) && Number(m?.item_count || 0) > 0;
}

/** 按所选组织节点筛材料：空=全部；部门=本部门及下级路径 */
function materialsInScope(materials, nodeId, scopeNode) {
  const rows = materials || [];
  if (!nodeId) return rows;
  const id = Number(nodeId);
  if (!Number.isFinite(id) || id <= 0) return rows;
  const prefix = (scopeNode?.path || scopeNode?.path_cache || "").replace(/\/$/, "");
  return rows.filter((m) => {
    if (Number(m.org_node_id) === id) return true;
    if (prefix && m.org_path) {
      const p = String(m.org_path);
      return p === prefix || p.startsWith(`${prefix}/`);
    }
    return false;
  });
}

export function MaterialsPanel({
  api,
  wrap,
  setMsg,
  sceneCode,
  deptNodes,
  rootNode,
  uploadNodeId,
  setUploadNodeId,
  materials,
  selectedIds,
  toggleMaterial,
  refreshMaterials,
  refreshOrg,
  canCreateReview,
  createReview,
  setSelectedIds,
  reviews,
  setReviewId,
  reviewId,
  review,
  canRun,
  loadReview,
  refreshReviews,
  findings,
  category,
  setCategory,
  severityFilter,
  setSeverityFilter,
  selected,
  setSelected,
  decisionNote,
  setDecisionNote,
  evidenceFocus,
  setEvidenceFocus,
  diffView,
  setDiffView,
}) {
  const [tab, setTab] = useState("materials");
  const scopeNode = useMemo(() => {
    if (!uploadNodeId) return rootNode || null;
    return deptNodes.find((n) => String(n.id) === String(uploadNodeId)) || rootNode || null;
  }, [uploadNodeId, deptNodes, rootNode]);
  const allRows = listMaterials(materials);
  const rows = useMemo(
    () => materialsInScope(allRows, uploadNodeId, scopeNode),
    [allRows, uploadNodeId, scopeNode]
  );
  const selectedDepts = useMemo(() => {
    const names = new Set(
      rows.filter((m) => selectedIds.includes(m.id)).map((m) => m.department_name || m.org_path || m.id)
    );
    return names.size;
  }, [rows, selectedIds]);
  const selectableInView = useMemo(() => rows.filter(canSelectMaterial).map((m) => m.id), [rows]);
  const rootLabel = rootNode?.name || rootNode?.path || "根节点";

  return (
    <DutyPage>
      <DutyHero
        title="审核"
        stats={[
          { value: rows.length, label: "材料" },
          { value: selectedIds.length, label: "已勾选" },
          { value: reviews.length, label: "审核单" },
        ]}
      />

      <DutyToolbar
        left={
          <DutySeg
            value={tab}
            onChange={setTab}
            options={[
              { id: "materials", label: "材料库" },
              { id: "reviews", label: "审核单" },
              { id: "results", label: `审核结果${findings?.length ? ` (${findings.length})` : ""}` },
            ]}
          />
        }
      />

      {tab === "materials" && (
        <div className="du-body has-side">
          <DutyPanel className="du-stage">
            <div className="du-upload-bar">
              <label className="du-inline-field">
                <span>查看范围 / 上传归属</span>
                <select value={uploadNodeId} onChange={(e) => setUploadNodeId(e.target.value)}>
                  <option value="">全部 · {rootLabel}</option>
                  {deptNodes.map((n) => (
                    <option key={n.id} value={n.id}>
                      {n.path || n.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="primary du-file-btn">
                上传材料
                <input
                  type="file"
                  accept=".doc,.docx,.pdf,.ppt,.pptx,.csv,.xlsx,.xls"
                  hidden
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (!f) return;
                    const stayOnAll = !uploadNodeId;
                    wrap(async () => {
                      // 选「全部」时不传归属，按文件名认/建部门；选了部门则作为优先归属
                      const nodeId = uploadNodeId ? Number(uploadNodeId) : null;
                      const r = await api.uploadMaterial(sceneCode, nodeId, f, true);
                      const note = (r.resolve_notes || r.warnings || []).filter(Boolean).join("；");
                      setMsg(
                        `已入库「${r.department_name || "部门"}」${r.item_count} 条 · ${r.filename || f.name} · v${r.version}` +
                          (note ? `（${note}）` : "")
                      );
                      // 组织树刷新失败也不能挡住材料列表更新，否则会出现「传了但看不见」
                      let orgRefreshNote = "";
                      try {
                        if (typeof refreshOrg === "function") await refreshOrg();
                      } catch (orgErr) {
                        orgRefreshNote = `；组织树刷新失败：${orgErr?.message || orgErr}`;
                      }
                      await refreshMaterials();
                      if (orgRefreshNote) {
                        setMsg(
                          `已入库「${r.department_name || "部门"}」${r.item_count} 条 · ${r.filename || f.name} · v${r.version}` +
                            (note ? `（${note}）` : "") +
                            orgRefreshNote
                        );
                      }
                      if (r.id && typeof setSelectedIds === "function") {
                        setSelectedIds((prev) => (prev.includes(r.id) ? prev : [...prev, r.id]));
                      }
                      // 在「全部」视图上传后仍留在全部，方便继续审所有材料
                      if (!stayOnAll && r.org_node_id) setUploadNodeId(String(r.org_node_id));
                    });
                    e.target.value = "";
                  }}
                />
              </label>
            </div>
            {!allRows.length ? (
              <DutyEmpty title="还没有可用材料" />
            ) : !rows.length ? (
              <DutyEmpty title="当前范围内没有材料" />
            ) : (
              <div className="du-card-grid">
                {rows.map((m) => {
                  const selectable = canSelectMaterial(m);
                  const checked = selectedIds.includes(m.id);
                  return (
                    <DutyListCard
                      key={m.id}
                      active={checked}
                      disabled={!selectable}
                      onClick={() => selectable && toggleMaterial(m.id)}
                      title={m.department_name || m.org_path || "未命名部门"}
                      meta={`${m.filename || "未命名文件"} · v${m.version} · ${m.item_count || 0} 条`}
                      badges={
                        <>
                          <DutyStatus value={m.status} />
                          {!m.org_node_id ? <DutyPill tone="warn">缺归属</DutyPill> : null}
                          {m.org_node_id && Number(m.item_count || 0) === 0 ? (
                            <DutyPill tone="warn">未解析出条目</DutyPill>
                          ) : null}
                          {m.pending_confirm ? <DutyPill tone="warn">待确认 {m.pending_confirm}</DutyPill> : null}
                          {checked ? <DutyPill tone="ok">已勾选</DutyPill> : null}
                        </>
                      }
                      actions={
                        <>
                          <button
                            type="button"
                            className="ghost"
                            onClick={(e) => {
                              e.stopPropagation();
                              wrap(async () => {
                                await api.openMaterialFile(m.id);
                                setMsg(`已打开「${m.filename || "材料文件"}」`);
                              });
                            }}
                          >
                            打开文件
                          </button>
                          {m.version > 1 ? (
                            <button
                              type="button"
                              className="ghost"
                              onClick={(e) => {
                                e.stopPropagation();
                                wrap(async () => {
                                  setDiffView(await api.materialDiff(m.id, m.version - 1, m.version));
                                });
                              }}
                            >
                              看改稿差异
                            </button>
                          ) : null}
                        </>
                      }
                    >
                      <div className="du-list-card__check">
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={!selectable}
                          onChange={() => selectable && toggleMaterial(m.id)}
                          onClick={(e) => e.stopPropagation()}
                        />
                        <span>{m.org_path || "组织路径未写入"}</span>
                      </div>
                    </DutyListCard>
                  );
                })}
              </div>
            )}

            {diffView && (
              <div className="du-diff">
                <div className="du-diff__head">
                  <strong>改稿差异</strong>
                  <button type="button" className="ghost" onClick={() => setDiffView(null)}>
                    关闭
                  </button>
                </div>
                <pre>{JSON.stringify(diffView.diff?.summary || diffView, null, 2)}</pre>
              </div>
            )}
          </DutyPanel>

          <aside className="card du-side">
            <div className="od-kicker">开审</div>
            <h3>开始审核</h3>
            <p className="lead">
              已勾选 <strong>{selectedIds.length}</strong> 份
              {selectedDepts ? ` · ${selectedDepts} 个部门` : ""}
            </p>
            <button
              type="button"
              className="primary"
              disabled={!canCreateReview}
              onClick={() =>
                wrap(async () => {
                  await createReview();
                  setTab("results");
                })
              }
            >
              开始审核
            </button>
            {!!reviews.length && (
              <div className="du-mini-list">
                <div className="od-kicker">最近审核</div>
                {reviews.slice(0, 5).map((r) => (
                  <button
                    key={r.id}
                    type="button"
                    className={`du-mini-item${reviewId === r.id ? " is-active" : ""}`}
                    onClick={() => {
                      setReviewId(r.id);
                      setTab("results");
                    }}
                  >
                    <strong>
                      #{r.id} {r.name}
                    </strong>
                    <span>
                      <DutyStatus value={r.status} /> · 材料 {(r.material_ids || []).length}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </aside>
        </div>
      )}

      {tab === "reviews" && (
        <DutyPanel>
          {!reviews.length ? (
            <DutyEmpty title="还没有审核单">
              <p>在「材料库」勾选材料后点「开始审核」，记录会出现在这里。</p>
            </DutyEmpty>
          ) : (
            <div className="du-card-grid du-card-grid--wide">
              {reviews.map((r) => (
                <DutyListCard
                  key={r.id}
                  active={reviewId === r.id}
                  title={`#${r.id} ${r.name || "未命名审核"}`}
                  meta={`材料 ${(r.material_ids || []).join(", ") || "无"}`}
                  badges={<DutyStatus value={r.status} />}
                  actions={
                    <button
                      type="button"
                      className="primary"
                      onClick={() => {
                        setReviewId(r.id);
                        setTab("results");
                      }}
                    >
                      {reviewId === r.id ? "查看结果" : "打开此审核"}
                    </button>
                  }
                />
              ))}
            </div>
          )}
        </DutyPanel>
      )}

      {tab === "results" && (
        <WorkbenchPanel
          api={api}
          wrap={wrap}
          setMsg={setMsg}
          reviewId={reviewId}
          review={review}
          canRun={canRun}
          loadReview={loadReview}
          refreshReviews={refreshReviews}
          findings={findings || []}
          category={category}
          setCategory={setCategory}
          severityFilter={severityFilter}
          setSeverityFilter={setSeverityFilter}
          selected={selected}
          setSelected={setSelected}
          decisionNote={decisionNote}
          setDecisionNote={setDecisionNote}
          evidenceFocus={evidenceFocus}
          setEvidenceFocus={setEvidenceFocus}
          embedded
        />
      )}
    </DutyPage>
  );
}

export function WorkbenchPanel({
  api,
  wrap,
  setMsg,
  reviewId,
  review,
  canRun,
  loadReview,
  refreshReviews,
  findings,
  category,
  setCategory,
  severityFilter,
  setSeverityFilter,
  selected,
  setSelected,
  decisionNote,
  setDecisionNote,
  evidenceFocus,
  setEvidenceFocus,
  embedded = false,
}) {
  // 机器结论可改写，提交时带走；换一条问题时重置
  const [editedSummary, setEditedSummary] = useState("");
  useEffect(() => {
    setEditedSummary(selected?.summary || "");
    setDecisionNote(selected?.human_note || "");
  }, [selected?.id]);

  const inCategory = useMemo(
    () => findings.filter((f) => !category || f.category === category),
    [findings, category]
  );
  const filtered = inCategory.filter((f) => !severityFilter || f.severity === severityFilter);
  const redCount = inCategory.filter((f) => f.severity === "red").length;
  const yellowCount = inCategory.filter((f) => f.severity === "yellow").length;
  const pendingHuman = findings.filter(
    (f) => !f.human_status || f.human_status === "pending"
  ).length;
  const categoryCounts = useMemo(() => {
    const map = { all: findings.length };
    for (const c of CATEGORIES) {
      if (!c.id) continue;
      map[c.id] = findings.filter((f) => f.category === c.id).length;
    }
    return map;
  }, [findings]);

  async function refreshFindingsAfterDecide() {
    await loadReview(reviewId);
    await refreshReviews();
    setSelected(null);
    setDecisionNote("");
    setEditedSummary("");
  }

  function buildDecisionNote(opinion, conclusion) {
    const parts = [];
    if (conclusion && conclusion !== (selected?.summary || "")) {
      parts.push(`改写结论：${conclusion}`);
    }
    if ((opinion || "").trim()) parts.push((opinion || "").trim());
    return parts.join("\n");
  }

  const body = (
    <>
      {!embedded && (
        <DutyHero
          title="审核结果"
          stats={[
            { value: findings.length, label: "问题" },
            { value: redCount, label: "红档" },
            { value: pendingHuman, label: "待人审" },
          ]}
        />
      )}

      <DutyToolbar
        left={
          <div className="du-context-chip">
            {reviewId ? (
              <>
                审核 <strong>#{reviewId}</strong>
                {review ? ` · ${statusLabel(review.status)}` : ""}
                {embedded ? ` · 问题 ${findings.length}` : ""}
                {pendingHuman ? ` · 待人审 ${pendingHuman}` : ""}
              </>
            ) : (
              "尚未选择审核单"
            )}
          </div>
        }
      >
        <button
          type="button"
          className="ghost"
          disabled={!canRun}
          title="会清空本单已有问题并重新机审，条数可能变化"
          onClick={() =>
            wrap(async () => {
              if (
                !window.confirm(
                  "重新跑审会清空本单当前问题并再跑一遍机审，人审结论也会一起清掉。确定继续？"
                )
              ) {
                return;
              }
              const r = await api.runReview(reviewId);
              setMsg(`审核完成：${r.finding_count} 条问题`);
              await loadReview(reviewId);
              await refreshReviews();
            })
          }
        >
          {embedded ? "重新跑审" : "跑交叉审核"}
        </button>
      </DutyToolbar>

      {!reviewId && (
        <DutyPanel>
          <DutyEmpty title="还没有当前审核">
            <p>请先到「审核」页勾选材料并点「开始审核」。</p>
          </DutyEmpty>
        </DutyPanel>
      )}

      {reviewId && !canRun && (
        <div className="du-banner du-banner--warn">
          <strong>还不能审核</strong>
          <span>当前审核材料不足。请回到「审核」页勾选材料后重试。</span>
        </div>
      )}

      {reviewId && (
        <div className="du-body has-side has-side--decide">
          <DutyPanel className="du-stage">
            <div className="du-filter-row">
              <DutySeg
                value={category || "all"}
                onChange={(id) => {
                  setCategory(id === "all" ? "" : id);
                  setSelected(null);
                }}
                options={CATEGORIES.map((c) => ({
                  id: c.id || "all",
                  label: `${c.label}${c.id ? ` ${categoryCounts[c.id] || 0}` : ` ${categoryCounts.all || 0}`}`,
                }))}
                ariaLabel="问题类别"
              />
              <div className="od-seg">
                <button
                  type="button"
                  className={!severityFilter ? "is-on" : ""}
                  onClick={() => setSeverityFilter("")}
                >
                  全部档 {inCategory.length}
                </button>
                <button
                  type="button"
                  className={severityFilter === "red" ? "is-on" : ""}
                  onClick={() => setSeverityFilter(severityFilter === "red" ? "" : "red")}
                  title={SEVERITY_BAND.red.meaning}
                >
                  红档 {redCount}
                </button>
                <button
                  type="button"
                  className={severityFilter === "yellow" ? "is-on" : ""}
                  onClick={() => setSeverityFilter(severityFilter === "yellow" ? "" : "yellow")}
                  title={SEVERITY_BAND.yellow.meaning}
                >
                  黄档 {yellowCount}
                </button>
              </div>
            </div>
            <div className="du-severity-legend" role="note">
              <strong>分档含义</strong>
              <span>
                <em className="du-severity du-severity--red">红档</em>
                {SEVERITY_BAND.red.meaning}
              </span>
              <span>
                <em className="du-severity du-severity--yellow">黄档</em>
                {SEVERITY_BAND.yellow.meaning}
              </span>
            </div>

            {!filtered.length ? (
              <DutyEmpty title="暂无问题">
                <p>开好审核后问题会出现在左侧列表；也可点「重新跑审」。</p>
              </DutyEmpty>
            ) : (
              <div className="du-finding-list">
                {filtered.map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    className={`du-finding-row${selected?.id === f.id ? " is-active" : ""}`}
                    onClick={() => setSelected(f)}
                  >
                    <span className={`du-severity du-severity--${f.severity === "red" ? "red" : "yellow"}`}>
                      {severityBandLabel(f.severity).short}
                    </span>
                    <div className="du-finding-row__main">
                      <div className="du-finding-row__title">{f.matter || "未命名事项"}</div>
                      <div className="du-finding-row__meta">
                        {CATEGORY_LABEL[f.category] || f.category || "未分类"}
                        {" · "}
                        {SOURCE_KIND_LABEL[f.source_kind] ||
                          f.source_kind ||
                          (f.channels || []).join("+") ||
                          "—"}
                        {" · 把握 "}
                        {confidenceLabel(f.confidence)}
                      </div>
                    </div>
                    <DutyStatus value={f.human_status} />
                  </button>
                ))}
              </div>
            )}
          </DutyPanel>

          <aside className="card du-side du-side--decide">
            {!selected ? (
              <>
                <div className="od-kicker">人审</div>
                <h3>点选左侧问题</h3>
                {!filtered.length ? (
                  <p className="du-meta-line">当前筛选下没有问题。</p>
                ) : (
                  <p className="du-meta-line">本筛选项下还有 {filtered.length} 条。</p>
                )}
              </>
            ) : (
              <>
                <div className="od-kicker">{CATEGORY_LABEL[selected.category] || selected.category}</div>
                <h3>{selected.matter}</h3>
                <div className="du-side-badges">
                  <span className={`du-severity du-severity--${selected.severity === "red" ? "red" : "yellow"}`}>
                    {severityBandLabel(selected.severity).short}
                  </span>
                  <DutyStatus value={selected.human_status} />
                  {selected.needs_human ? <DutyPill tone="warn">须人审</DutyPill> : null}
                </div>
                <div className="du-meta-line">部门：{(selected.departments || []).join("、") || "—"}</div>
                <div className="du-meta-line">
                  把握：{confidenceLabel(selected.confidence)}
                </div>

                <div className="du-severity-reason">
                  <div className="od-kicker">风险分档</div>
                  <p>
                    <span className="rw-k">本条依据</span>
                    {" "}
                    {(() => {
                      const band = severityBandLabel(selected.severity);
                      const raw = String(selected.severity_reason || "").trim();
                      // 旧数据/旧接口可能把「黄档含义」又拼进了依据里，这里剥掉只留真正理由
                      const m = raw.match(/本条依据[：:]\s*([\s\S]+)$/);
                      let reason = (m ? m[1] : raw).trim();
                      reason = reason
                        .replace(
                          /^(红档|黄档|绿档)(?:（[^）]*）)?\s*[—\-：:]\s*(?:牵涉面大[^。]*。|需要改写[^。]*。|仅作提示[^。]*。)?\s*/u,
                          ""
                        )
                        .replace(band.meaning, "")
                        .replace(band.title, "")
                        .replace(/^[\s—\-：:]+/, "")
                        .trim();
                      if (
                        !reason ||
                        reason === band.meaning ||
                        reason === band.title
                      ) {
                        return "按本条实际影响判定；重新跑审后会写入更具体说明。";
                      }
                      return reason;
                    })()}
                  </p>
                  {selected.review_hint ? (
                    <p className="du-severity-reason__hint">
                      <span className="rw-k">处理建议</span> {selected.review_hint}
                    </p>
                  ) : null}
                </div>

                <div className="du-evidence">
                  <div className="od-kicker">依据原文</div>
                  {(selected.evidence || []).length ? (
                    (selected.evidence || []).map((ev, i) => {
                      const channelLabel =
                        EVIDENCE_CHANNEL_LABEL[ev.from_channel] ||
                        ev.source_display ||
                        "材料原文";
                      const head = [channelLabel, ev.department, ev.role]
                        .map((x) => String(x || "").trim())
                        .filter(Boolean)
                        .join(" · ");
                      return (
                        <div key={i} className="du-evidence-item">
                          {head ? <strong>{head}</strong> : null}
                          <div>{ev.text}</div>
                          {ev.source_ref && (
                            <button
                              type="button"
                              className="ghost"
                              onClick={() => setEvidenceFocus(ev)}
                            >
                              出处：{ev.source_ref}
                            </button>
                          )}
                        </div>
                      );
                    })
                  ) : (
                    <p className="du-meta-line">暂无摘录到材料原文。</p>
                  )}
                </div>

                <label className="du-field">
                  机器结论（可改写）
                  <textarea
                    className="du-decide-textarea"
                    rows={5}
                    value={editedSummary}
                    onChange={(e) => setEditedSummary(e.target.value)}
                    placeholder="可直接改写结论，改写后点采纳会按「改写结论」进飞轮"
                  />
                </label>
                <label className="du-field">
                  人审意见
                  <textarea
                    className="du-decide-textarea"
                    rows={3}
                    value={decisionNote}
                    onChange={(e) => setDecisionNote(e.target.value)}
                    placeholder="采纳可简写；不采纳请说明为何是误报（飞轮要用）"
                  />
                </label>
                <div className="actions du-decide-actions">
                  <button
                    type="button"
                    className="primary"
                    onClick={() =>
                      wrap(async () => {
                        const conclusion = (editedSummary || "").trim() || selected.summary || "";
                        const changed = conclusion !== (selected.summary || "").trim();
                        const note =
                          buildDecisionNote(decisionNote, conclusion) ||
                          (changed ? "改写后采纳" : "采纳");
                        // 改过结论 → revised；原样通过 → accepted
                        await api.decide(selected.id, changed ? "revised" : "accepted", note);
                        setMsg(changed ? "已改写并采纳" : "已采纳");
                        await refreshFindingsAfterDecide();
                      })
                    }
                  >
                    采纳
                  </button>
                  <button
                    type="button"
                    className="danger"
                    onClick={() =>
                      wrap(async () => {
                        const opinion = (decisionNote || "").trim();
                        if (!opinion) throw new Error("不采纳请填写人审意见，便于后续改进规则");
                        const conclusion = (editedSummary || "").trim();
                        const note = buildDecisionNote(opinion, conclusion) || opinion;
                        await api.decide(selected.id, "rejected", note);
                        setMsg("已标为不采纳");
                        await refreshFindingsAfterDecide();
                      })
                    }
                  >
                    不采纳
                  </button>
                  <button
                    type="button"
                    className="ghost"
                    onClick={() =>
                      wrap(async () => {
                        const note =
                          buildDecisionNote(decisionNote, (editedSummary || "").trim()) ||
                          "确认例外";
                        await api.decide(selected.id, "exception", note);
                        setMsg("已确认例外");
                        await refreshFindingsAfterDecide();
                      })
                    }
                  >
                    确认例外
                  </button>
                </div>
              </>
            )}
          </aside>
        </div>
      )}

      {evidenceFocus && (
        <div className="od-sheet" role="dialog" aria-modal="true">
          <button type="button" className="od-sheet__mask" aria-label="关闭" onClick={() => setEvidenceFocus(null)} />
          <div className="od-sheet__panel card">
            <h3>出处定位</h3>
            <p className="lead">{evidenceFocus.source_ref || evidenceFocus.matter}</p>
            <div className="du-evidence-item">
              {evidenceFocus.text || evidenceFocus.duty_text || JSON.stringify(evidenceFocus)}
            </div>
            <button type="button" className="ghost" onClick={() => setEvidenceFocus(null)}>
              关闭
            </button>
          </div>
        </div>
      )}
    </>
  );

  return embedded ? body : <DutyPage>{body}</DutyPage>;
}

export function ReportsPanel({
  api,
  wrap,
  setMsg,
  reviewId,
  review,
  report,
  setReport,
  refreshReviews,
  loadReview,
}) {
  const finalized = review?.status === "finalized";
  const pendingHuman = Number(review?.pending_human || 0);
  const canGenerate = Boolean(reviewId) && pendingHuman === 0;
  const [reportMeta, setReportMeta] = useState({ verified: false, stale: false, message: "" });

  const doGenerate = () =>
    wrap(async () => {
      const r = await api.finalizeReview(reviewId);
      setMsg(`${finalized ? "报告已重新生成" : "报告已生成"} · ${r.manifest_sha256?.slice(0, 12) || ""}…`);
      await refreshReviews();
      await loadReview(reviewId);
      const rep = await api.reviewReport(reviewId);
      setReport(rep.markdown || "");
      setReportMeta({
        verified: Boolean(rep.verified),
        stale: Boolean(rep.stale),
        message: rep.message || "",
      });
    });

  useEffect(() => {
    if (!reviewId) {
      setReport("");
      setReportMeta({ verified: false, stale: false, message: "" });
      return;
    }
    let cancelled = false;
    wrap(async () => {
      const r = await api.reviewReport(reviewId);
      if (cancelled) return;
      setReport(r.markdown || "");
      setReportMeta({
        verified: Boolean(r.verified),
        stale: Boolean(r.stale),
        message: r.message || "",
      });
      if (r.stale) setMsg(r.message || "报告校验未通过，请重新生成后再下载");
      else if (r.finalized && r.verified) setMsg("已加载正式报告");
      else if (!r.finalized) setMsg("当前为预览报告");
    });
    return () => {
      cancelled = true;
    };
  }, [reviewId]);

  return (
    <DutyPage className="du--reports">
      <DutyHero
        title="报告中心"
        stats={[
          { value: reviewId ? `#${reviewId}` : "—", label: "审核" },
          { value: statusLabel(review?.status), label: "状态" },
          { value: pendingHuman, label: "待人审" },
        ]}
      />

      <DutyToolbar>
        <button
          type="button"
          className={canGenerate ? "primary" : "ghost"}
          disabled={!reviewId || pendingHuman > 0}
          title={
            pendingHuman > 0
              ? `还有 ${pendingHuman} 条未人审`
              : finalized
                ? "按当前人审结论重新生成并覆盖下载件"
                : "按人审结论生成正式报告"
          }
          onClick={doGenerate}
        >
          {finalized ? "重新生成报告" : "生成报告"}
        </button>
        <button
          type="button"
          className="ghost"
          disabled={!reviewId || !finalized || reportMeta.stale}
          title={
            reportMeta.stale
              ? "校验未通过，请先重新生成"
              : finalized
                ? "下载 Word"
                : "请先生成报告"
          }
          onClick={() =>
            wrap(async () => {
              await api.downloadReviewReport(reviewId, "docx");
              setMsg("已开始下载 Word 报告");
            })
          }
        >
          下载 Word
        </button>
        <button
          type="button"
          className="ghost"
          disabled={!reviewId || !finalized || reportMeta.stale}
          title={
            reportMeta.stale
              ? "校验未通过，请先重新生成"
              : finalized
                ? "下载 Markdown"
                : "请先生成报告"
          }
          onClick={() =>
            wrap(async () => {
              await api.downloadReviewReport(reviewId, "md");
              setMsg("已开始下载 Markdown 报告");
            })
          }
        >
          下载 Markdown
        </button>
      </DutyToolbar>

      <DutyPanel className="du-report-panel">
        {!reviewId ? (
          <DutyEmpty title="请先选择审核单">
            <p>在顶栏选好组织与审核；也可到「审核」页开审后再回来。</p>
          </DutyEmpty>
        ) : pendingHuman > 0 ? (
          <DutyEmpty title={`还有 ${pendingHuman} 条问题未人审`}>
            <p>请到「审核 → 审核结果」对每条点「采纳」或「不采纳」，全部处理完才能生成报告。</p>
          </DutyEmpty>
        ) : !report ? (
          <DutyEmpty
            title="还没有报告"
            actions={
              <button
                type="button"
                className="primary"
                disabled={!canGenerate}
                onClick={doGenerate}
              >
                生成报告
              </button>
            }
          >
            <p>人审已完成，可生成正式内部报告，再下载 Word / Markdown。</p>
          </DutyEmpty>
        ) : (
          <article className="du-report">
            <div className="du-report__watermark">仅内部使用 · 不进正式发文</div>
            {!finalized ? (
              <p className="du-meta-line">当前为预览；点「生成报告」后才能下载正式文件。</p>
            ) : null}
            {reportMeta.stale ? (
              <p className="du-meta-line">
                {reportMeta.message || "报告校验未通过，请点「重新生成报告」后再下载。"}
              </p>
            ) : null}
            <MarkdownReport source={report} />
          </article>
        )}
      </DutyPanel>
    </DutyPage>
  );
}

export function AssignPanel({ api, wrap, reviewId, assignKw, setAssignKw, assignResult, setAssignResult }) {
  const items = assignResult?.items || [];
  return (
    <DutyPage>
      <DutyHero
        title="难定责查询"
        stats={[
          { value: reviewId ? `#${reviewId}` : "—", label: "联审" },
          { value: assignResult?.status || "—", label: "结果" },
          { value: items.length, label: "命中" },
        ]}
      />

      <DutyToolbar
        left={
          <div className="od-search" style={{ minWidth: 280 }}>
            <input
              value={assignKw}
              onChange={(e) => setAssignKw(e.target.value)}
              placeholder="输入事项，如：年度军事训练"
              onKeyDown={(e) => {
                if (e.key === "Enter" && reviewId) {
                  wrap(async () => setAssignResult(await api.reviewAssignQuery(reviewId, assignKw)));
                }
              }}
            />
          </div>
        }
      >
        <button
          type="button"
          className="primary"
          disabled={!reviewId}
          onClick={() =>
            wrap(async () => setAssignResult(await api.reviewAssignQuery(reviewId, assignKw)))
          }
        >
          查询
        </button>
      </DutyToolbar>

      <DutyPanel>
        {!reviewId ? (
          <DutyEmpty title="请先选择联审">
            <p>难定责查询基于当前联审里的材料，先到「材料与联审」开审或选用。</p>
          </DutyEmpty>
        ) : !assignResult ? (
          <DutyEmpty title="输入事项后查询" />
        ) : (
          <div className="du-assign">
            <div className={`du-banner ${assignResult.status === "hard_to_assign" ? "du-banner--warn" : "du-banner--ok"}`}>
              <strong>{assignResult.status}</strong>
              <span>{assignResult.summary}</span>
            </div>
            <div className="du-card-grid">
              {items.map((it) => (
                <DutyListCard
                  key={it.id}
                  title={`${it.department_name} · ${it.role}`}
                  meta={it.matter_title}
                  badges={it.source_ref ? <DutyPill>{it.source_ref}</DutyPill> : null}
                />
              ))}
              {!items.length && <p className="lead">没有命中条目。</p>}
            </div>
          </div>
        )}
      </DutyPanel>
    </DutyPage>
  );
}

export function ImprovePanel(props) {
  return <RulesWorkspace {...props} />;
}

