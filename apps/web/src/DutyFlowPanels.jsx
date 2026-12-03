import React, { useMemo, useState } from "react";
import {
  CATEGORIES,
  CATEGORY_LABEL,
  DutyEmpty,
  DutyHero,
  DutyListCard,
  DutyPage,
  DutyPanel,
  DutyPill,
  DutySeg,
  DutyStatus,
  DutyToolbar,
} from "./dutyUi.jsx";

function readyMaterials(materials) {
  return (materials || []).filter((m) => m.org_node_id && m.item_count > 0);
}

export function MaterialsPanel({
  api,
  wrap,
  setMsg,
  sceneCode,
  deptNodes,
  uploadNodeId,
  setUploadNodeId,
  materials,
  selectedIds,
  toggleMaterial,
  refreshMaterials,
  canCreateReview,
  createReview,
  reviews,
  setReviewId,
  reviewId,
  diffView,
  setDiffView,
}) {
  const [tab, setTab] = useState("materials");
  const rows = readyMaterials(materials);
  const selectedDepts = useMemo(() => {
    const names = new Set(
      rows.filter((m) => selectedIds.includes(m.id)).map((m) => m.department_name || m.org_path || m.id)
    );
    return names.size;
  }, [rows, selectedIds]);

  return (
    <DutyPage>
      <DutyHero
        title="材料与联审"
        desc="先给材料选好组织树上的归属再上传；勾选至少两份不同部门材料，发起交叉联审。这里不搞「批次」。"
        stats={[
          { value: rows.length, label: "可用材料" },
          { value: selectedIds.length, label: "已勾选" },
          { value: reviews.length, label: "联审数" },
        ]}
      />

      <DutyToolbar
        left={
          <DutySeg
            value={tab}
            onChange={setTab}
            options={[
              { id: "materials", label: "材料库" },
              { id: "reviews", label: "联审列表" },
            ]}
          />
        }
      >
        <button type="button" className="ghost" onClick={() => wrap(() => refreshMaterials())}>
          刷新
        </button>
        <button
          type="button"
          className="ghost"
          onClick={() =>
            wrap(async () => {
              const r = await api.ingestSampleMaterials(sceneCode);
              setMsg(`样例已入库 ${r.count} 份`);
              await refreshMaterials();
            })
          }
        >
          导入样例
        </button>
      </DutyToolbar>

      {tab === "materials" && (
        <div className="du-body has-side">
          <DutyPanel className="du-stage">
            <div className="du-upload-bar">
              <label className="du-inline-field">
                <span>归属部门</span>
                <select value={uploadNodeId} onChange={(e) => setUploadNodeId(e.target.value)}>
                  {!deptNodes.length && <option value="">请先维护组织树</option>}
                  {deptNodes.map((n) => (
                    <option key={n.id} value={n.id}>
                      {n.path || n.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className={`primary du-file-btn${!uploadNodeId ? " is-disabled" : ""}`}>
                上传职责清单
                <input
                  type="file"
                  hidden
                  disabled={!uploadNodeId}
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (!f) return;
                    wrap(async () => {
                      const r = await api.uploadMaterial(sceneCode, Number(uploadNodeId), f, true);
                      setMsg(`已入库 ${r.item_count} 条（${r.department_name || "节点"} · v${r.version}）`);
                      await refreshMaterials();
                    });
                    e.target.value = "";
                  }}
                />
              </label>
            </div>

            {!rows.length ? (
              <DutyEmpty
                title="还没有可用材料"
                actions={
                  <>
                    <button
                      type="button"
                      className="primary"
                      onClick={() =>
                        wrap(async () => {
                          const r = await api.ingestSampleMaterials(sceneCode);
                          setMsg(`样例已入库 ${r.count} 份`);
                          await refreshMaterials();
                        })
                      }
                    >
                      一键导入样例
                    </button>
                  </>
                }
              >
                <p>从上方选归属部门后上传 Word / PDF / PPT，或先导入样例走通流程。</p>
              </DutyEmpty>
            ) : (
              <div className="du-card-grid">
                {rows.map((m) => {
                  const checked = selectedIds.includes(m.id);
                  return (
                    <DutyListCard
                      key={m.id}
                      active={checked}
                      onClick={() => toggleMaterial(m.id)}
                      title={m.department_name || m.org_path || "未命名部门"}
                      meta={`${m.filename || "未命名文件"} · v${m.version} · ${m.item_count} 条`}
                      badges={
                        <>
                          <DutyStatus value={m.status} />
                          {m.pending_confirm ? <DutyPill tone="warn">待确认 {m.pending_confirm}</DutyPill> : null}
                          {checked ? <DutyPill tone="ok">已勾选</DutyPill> : null}
                        </>
                      }
                      actions={
                        m.version > 1 ? (
                          <button
                            type="button"
                            className="ghost"
                            onClick={() =>
                              wrap(async () => {
                                setDiffView(await api.materialDiff(m.id, m.version - 1, m.version));
                              })
                            }
                          >
                            看改稿差异
                          </button>
                        ) : null
                      }
                    >
                      <div className="du-list-card__check">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleMaterial(m.id)}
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
            <div className="od-kicker">交叉联审</div>
            <h3>发起联审</h3>
            <p className="lead">
              已勾选 <strong>{selectedIds.length}</strong> 份材料
              {selectedDepts ? `，约 ${selectedDepts} 个部门` : ""}。至少 2 份才能开审。
            </p>
            <button
              type="button"
              className="primary"
              disabled={!canCreateReview}
              onClick={() => wrap(createReview)}
            >
              用勾选材料开联审
            </button>
            <div className="du-side-tip">开审后请到「审核工作台」跑互核并做人审。</div>
            {!!reviews.length && (
              <div className="du-mini-list">
                <div className="od-kicker">最近联审</div>
                {reviews.slice(0, 5).map((r) => (
                  <button
                    key={r.id}
                    type="button"
                    className={`du-mini-item${reviewId === r.id ? " is-active" : ""}`}
                    onClick={() => setReviewId(r.id)}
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
            <DutyEmpty title="还没有联审">
              <p>在「材料库」勾选材料后开联审，记录会出现在这里。</p>
            </DutyEmpty>
          ) : (
            <div className="du-card-grid du-card-grid--wide">
              {reviews.map((r) => (
                <DutyListCard
                  key={r.id}
                  active={reviewId === r.id}
                  title={`#${r.id} ${r.name || "未命名联审"}`}
                  meta={`材料 ${(r.material_ids || []).join(", ") || "无"}`}
                  badges={<DutyStatus value={r.status} />}
                  actions={
                    <button type="button" className="primary" onClick={() => setReviewId(r.id)}>
                      {reviewId === r.id ? "当前选用" : "选用此联审"}
                    </button>
                  }
                />
              ))}
            </div>
          )}
        </DutyPanel>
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
  assignee,
  setAssignee,
  returnNote,
  setReturnNote,
  evidenceFocus,
  setEvidenceFocus,
}) {
  const filtered = findings.filter((f) => !severityFilter || f.severity === severityFilter);
  const redCount = findings.filter((f) => f.severity === "red").length;
  const yellowCount = findings.filter((f) => f.severity !== "red").length;
  const pendingHuman = findings.filter((f) => f.needs_human || f.human_status === "pending").length;

  return (
    <DutyPage>
      <DutyHero
        title="审核工作台"
        desc="对当前联审跑互核，再按红/黄问题做人审。机器只提问，不定权。"
        stats={[
          { value: findings.length, label: "问题" },
          { value: redCount, label: "红档" },
          { value: pendingHuman, label: "待人审" },
        ]}
      />

      <DutyToolbar
        left={
          <div className="du-context-chip">
            {reviewId ? (
              <>
                联审 <strong>#{reviewId}</strong>
                {review ? ` · ${review.status}` : ""}
                {review?.assignee ? ` · 分派 ${review.assignee}` : ""}
              </>
            ) : (
              "尚未选择联审"
            )}
          </div>
        }
      >
        <input
          className="du-compact-input"
          value={assignee}
          onChange={(e) => setAssignee(e.target.value)}
          placeholder="分派给"
        />
        <button
          type="button"
          className="ghost"
          disabled={!reviewId}
          onClick={() =>
            wrap(async () => {
              await api.assignReview(reviewId, assignee);
              setMsg(`已分派给 ${assignee}`);
              await loadReview(reviewId);
              await refreshReviews();
            })
          }
        >
          分派
        </button>
        <button
          type="button"
          className="primary"
          disabled={!canRun}
          onClick={() =>
            wrap(async () => {
              const r = await api.runReview(reviewId);
              setMsg(`联审完成：${r.finding_count} 条问题`);
              await loadReview(reviewId);
              await refreshReviews();
            })
          }
        >
          跑交叉联审
        </button>
      </DutyToolbar>

      {!reviewId && (
        <DutyPanel>
          <DutyEmpty title="还没有当前联审">
            <p>请先到「材料与联审」勾选材料并开审，再回到这里跑互核。</p>
          </DutyEmpty>
        </DutyPanel>
      )}

      {reviewId && !canRun && (
        <div className="du-banner du-banner--warn">
          <strong>还不能联审</strong>
          <span>当前联审材料不足。请回到「材料与联审」重新勾选至少两份材料。</span>
        </div>
      )}

      {reviewId && (
        <div className="du-body has-side">
          <DutyPanel className="du-stage">
            <div className="du-filter-row">
              <DutySeg
                value={category || "all"}
                onChange={(id) => setCategory(id === "all" ? "" : id)}
                options={CATEGORIES.map((c) => ({ id: c.id || "all", label: c.label }))}
                ariaLabel="问题类别"
              />
              <div className="od-seg">
                <button
                  type="button"
                  className={!severityFilter ? "is-on" : ""}
                  onClick={() => setSeverityFilter("")}
                >
                  全部档 {findings.length}
                </button>
                <button
                  type="button"
                  className={severityFilter === "red" ? "is-on" : ""}
                  onClick={() => setSeverityFilter(severityFilter === "red" ? "" : "red")}
                >
                  红 {redCount}
                </button>
                <button
                  type="button"
                  className={severityFilter === "yellow" ? "is-on" : ""}
                  onClick={() => setSeverityFilter(severityFilter === "yellow" ? "" : "yellow")}
                >
                  黄 {yellowCount}
                </button>
              </div>
            </div>

            {(review?.pipeline_trace || []).length > 0 && (
              <div className="du-trace">
                轨迹：{(review.pipeline_trace || []).map((s) => s.stage || s).join(" → ")}
              </div>
            )}

            {!filtered.length ? (
              <DutyEmpty title="暂无问题">
                <p>开好联审后点「跑交叉联审」。有结果后会出现在左侧列表。</p>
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
                      {f.severity === "red" ? "红" : "黄"}
                    </span>
                    <div className="du-finding-row__main">
                      <div className="du-finding-row__title">{f.matter || "未命名事项"}</div>
                      <div className="du-finding-row__meta">
                        {CATEGORY_LABEL[f.category] || f.category || "未分类"}
                        {" · "}
                        {f.source_kind || (f.channels || []).join("+") || "—"}
                        {" · 把握 "}
                        {f.confidence ?? "—"}
                      </div>
                    </div>
                    <DutyStatus value={f.human_status} />
                  </button>
                ))}
              </div>
            )}
          </DutyPanel>

          <aside className="card du-side">
            {!selected ? (
              <>
                <div className="od-kicker">人审</div>
                <h3>点选左侧问题</h3>
                <p className="lead">查看摘要、证据，再决定采纳、不采纳、改判或确认例外。</p>
                <div className="du-return-box">
                  <div className="od-kicker">退回改稿</div>
                  <input
                    value={returnNote}
                    onChange={(e) => setReturnNote(e.target.value)}
                    placeholder="退回说明"
                  />
                  <button
                    type="button"
                    className="danger"
                    disabled={!reviewId}
                    onClick={() =>
                      wrap(async () => {
                        await api.returnReview(reviewId, returnNote || "请按审核意见改稿后再传");
                        setMsg("已退回改稿");
                        await loadReview(reviewId);
                        await refreshReviews();
                      })
                    }
                  >
                    退回整单
                  </button>
                </div>
              </>
            ) : (
              <>
                <div className="od-kicker">{CATEGORY_LABEL[selected.category] || selected.category}</div>
                <h3>{selected.matter}</h3>
                <div className="du-side-badges">
                  <span className={`du-severity du-severity--${selected.severity === "red" ? "red" : "yellow"}`}>
                    {selected.severity === "red" ? "红档" : "黄档"}
                  </span>
                  <DutyStatus value={selected.human_status} />
                  {selected.needs_human ? <DutyPill tone="warn">须人审</DutyPill> : null}
                </div>
                <p className="lead">{selected.summary}</p>
                <div className="du-meta-line">部门：{(selected.departments || []).join("、") || "—"}</div>

                <div className="du-evidence">
                  {(selected.evidence || []).map((ev, i) => (
                    <div key={i} className="du-evidence-item">
                      <strong>
                        {ev.from_channel ? `[${ev.from_channel}] ` : ""}
                        {ev.department} · {ev.role}
                      </strong>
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
                  ))}
                </div>

                <label>
                  人审理由
                  <input
                    value={decisionNote}
                    onChange={(e) => setDecisionNote(e.target.value)}
                    placeholder="改判必填；其余可简写"
                  />
                </label>
                <div className="actions">
                  <button
                    type="button"
                    className="primary"
                    onClick={() =>
                      wrap(async () => {
                        await api.decide(selected.id, "accepted", decisionNote || "采纳");
                        setMsg("已采纳");
                        setDecisionNote("");
                        await loadReview(reviewId);
                        setSelected(null);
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
                        await api.decide(selected.id, "rejected", decisionNote || "误报");
                        setMsg("已标为不采纳");
                        setDecisionNote("");
                        await loadReview(reviewId);
                        setSelected(null);
                      })
                    }
                  >
                    不采纳
                  </button>
                  <button
                    type="button"
                    className="warn"
                    onClick={() =>
                      wrap(async () => {
                        if (!decisionNote.trim()) throw new Error("改判请填写理由");
                        await api.decide(selected.id, "revised", decisionNote);
                        setMsg("已改判");
                        setDecisionNote("");
                        await loadReview(reviewId);
                      })
                    }
                  >
                    改判
                  </button>
                  <button
                    type="button"
                    className="ghost"
                    onClick={() =>
                      wrap(async () => {
                        await api.decide(selected.id, "exception", decisionNote || "确认例外");
                        setMsg("已确认例外");
                        setDecisionNote("");
                        await loadReview(reviewId);
                        setSelected(null);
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
    </DutyPage>
  );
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
  return (
    <DutyPage>
      <DutyHero
        title="报告中心"
        desc="内部审核报告可预览、校验、定稿导出。报告仅内部使用，不进正式发文。"
        stats={[
          { value: reviewId ? `#${reviewId}` : "—", label: "联审" },
          { value: review?.status || "—", label: "状态" },
          { value: review?.finding_count ?? "—", label: "问题数" },
        ]}
      />

      <DutyToolbar>
        <button
          type="button"
          className="ghost"
          disabled={!reviewId}
          onClick={() =>
            wrap(async () => {
              const r = await api.reviewReport(reviewId);
              setReport(r.markdown || "");
              setMsg(r.verified ? "报告已校验" : "已生成预览（未定稿）");
            })
          }
        >
          查看报告
        </button>
        <button
          type="button"
          className="ghost"
          disabled={!reviewId}
          onClick={() =>
            wrap(async () => {
              const r = await api.verifyReviewReport(reviewId);
              setMsg(r.ok ? "哈希校验通过" : "校验未通过");
            })
          }
        >
          校验哈希
        </button>
        <button
          type="button"
          className="primary"
          disabled={!reviewId}
          onClick={() =>
            wrap(async () => {
              const r = await api.finalizeReview(reviewId);
              setMsg(`联审已定稿 · ${r.manifest_sha256?.slice(0, 12) || ""}…`);
              await refreshReviews();
              await loadReview(reviewId);
              const rep = await api.reviewReport(reviewId);
              setReport(rep.markdown || "");
            })
          }
        >
          定稿
        </button>
      </DutyToolbar>

      <DutyPanel className="du-report-panel">
        {!reviewId ? (
          <DutyEmpty title="请先选择联审">
            <p>在顶栏或「材料与联审」里选用一份联审，再生成报告。</p>
          </DutyEmpty>
        ) : !report ? (
          <DutyEmpty
            title="还没有报告预览"
            actions={
              <button
                type="button"
                className="primary"
                onClick={() =>
                  wrap(async () => {
                    const r = await api.reviewReport(reviewId);
                    setReport(r.markdown || "");
                    setMsg(r.verified ? "报告已校验" : "已生成预览（未定稿）");
                  })
                }
              >
                生成预览
              </button>
            }
          >
            <p>点「查看报告」生成 Markdown 预览；确认无误后再定稿。</p>
          </DutyEmpty>
        ) : (
          <article className="du-report">
            <div className="du-report__watermark">仅内部使用 · 不进正式发文</div>
            <pre>{report}</pre>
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
        title="难落责查询"
        desc="给定一件事，看当前联审勾选材料里谁主责、谁配合，辅助判断难落责问题。"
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
            <p>难落责查询基于当前联审里的材料，先到「材料与联审」开审或选用。</p>
          </DutyEmpty>
        ) : !assignResult ? (
          <DutyEmpty title="输入事项后查询">
            <p>例如「营区消防」「训练计划审批」。系统会从当前材料里找主责与配合。</p>
          </DutyEmpty>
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

export function ImprovePanel({
  api,
  wrap,
  setMsg,
  sceneCode,
  suggestions,
  feedbackEvents,
  workTopics,
  refreshImprove,
  proposeMatter,
  setProposeMatter,
  proposeRef,
  setProposeRef,
  topicTitle,
  setTopicTitle,
}) {
  const [tab, setTab] = useState("rules");

  return (
    <DutyPage>
      <DutyHero
        title="规则与经验"
        desc="知识库挖规则、人审飞轮只出建议；人确认后才进正式规则。经验不跨组织结构串用。"
        stats={[
          { value: (suggestions || []).length, label: "待确认" },
          { value: (feedbackEvents || []).length, label: "经验" },
          { value: (workTopics || []).filter((t) => t.status !== "covered").length, label: "主题缺口" },
        ]}
      />

      <DutyToolbar
        left={
          <DutySeg
            value={tab}
            onChange={setTab}
            options={[
              { id: "rules", label: "规则建议" },
              { id: "flywheel", label: "人审经验" },
              { id: "topics", label: "工作主题" },
            ]}
          />
        }
      >
        <button type="button" className="ghost" onClick={() => wrap(() => refreshImprove())}>
          刷新
        </button>
      </DutyToolbar>

      {tab === "rules" && (
        <div className="du-body has-side">
          <DutyPanel className="du-stage">
            {!(suggestions || []).length ? (
              <DutyEmpty title="暂无待确认建议">
                <p>在右侧填写事项和知识出处后提出建议。没有出处不能过闸。</p>
              </DutyEmpty>
            ) : (
              <div className="du-card-grid">
                {suggestions.map((s) => (
                  <DutyListCard
                    key={s.id}
                    title={`#${s.id} · ${s.check_type || "规则"}`}
                    meta={`${s.source || "来源未知"} · ${s.status}`}
                    badges={<DutyStatus value={s.status} />}
                    actions={
                      s.status === "pending" ? (
                        <>
                          <button
                            type="button"
                            className="primary"
                            onClick={() =>
                              wrap(async () => {
                                await api.decideRuleSuggestion(s.id, "accept");
                                setMsg(`已接受建议 #${s.id}`);
                                await refreshImprove();
                              })
                            }
                          >
                            接受
                          </button>
                          <button
                            type="button"
                            className="ghost"
                            onClick={() =>
                              wrap(async () => {
                                await api.decideRuleSuggestion(s.id, "reject", "范围不对");
                                setMsg(`已拒绝建议 #${s.id}`);
                                await refreshImprove();
                              })
                            }
                          >
                            拒绝
                          </button>
                        </>
                      ) : null
                    }
                  >
                    <pre className="du-mini-pre">{JSON.stringify(s.definition || {}, null, 2)}</pre>
                  </DutyListCard>
                ))}
              </div>
            )}
          </DutyPanel>
          <aside className="card du-side">
            <div className="od-kicker">提出建议</div>
            <h3>从知识片段起草</h3>
            <label>
              事项名称
              <input value={proposeMatter} onChange={(e) => setProposeMatter(e.target.value)} />
            </label>
            <label>
              出处
              <input
                value={proposeRef}
                onChange={(e) => setProposeRef(e.target.value)}
                placeholder="如 kb:doc1"
              />
            </label>
            <button
              type="button"
              className="primary"
              onClick={() =>
                wrap(async () => {
                  if (!proposeMatter.trim()) throw new Error("请填写事项名称");
                  const r = await api.proposeRuleSuggestions(sceneCode, {
                    matters: [proposeMatter],
                    source_refs: proposeRef.trim() ? [{ ref: proposeRef.trim() }] : [],
                    scope_level: "*",
                  });
                  const rows = r.suggestions || [];
                  const blocked = rows.find((s) => s.status === "failed_gate");
                  if (blocked) setMsg(`未过闸门：${blocked.reject_reason || "缺少知识出处"}`);
                  else setMsg(`已提出 ${rows.length} 条待确认建议`);
                  await refreshImprove();
                })
              }
            >
              提出建议
            </button>
          </aside>
        </div>
      )}

      {tab === "flywheel" && (
        <div className="du-body has-side">
          <DutyPanel className="du-stage">
            {!(feedbackEvents || []).length ? (
              <DutyEmpty title="还没有人审经验">
                <p>在工作台做驳回/改判后，经验会出现在这里。</p>
              </DutyEmpty>
            ) : (
              <div className="du-card-grid">
                {feedbackEvents.map((e) => (
                  <DutyListCard
                    key={e.id}
                    title={`#${e.id} · ${e.action}`}
                    meta={`${e.promotion_status}${e.learnable ? "" : " · 不可学"}`}
                    badges={<DutyStatus value={e.promotion_status} />}
                    actions={
                      e.promotion_status !== "disabled" ? (
                        <button
                          type="button"
                          className="ghost"
                          onClick={() =>
                            wrap(async () => {
                              await api.disableFeedback(e.id);
                              setMsg(`已停用经验 #${e.id}`);
                              await refreshImprove();
                            })
                          }
                        >
                          停用学习
                        </button>
                      ) : null
                    }
                  >
                    <p className="lead" style={{ margin: 0 }}>
                      {e.reason || "（无理由）"}
                    </p>
                  </DutyListCard>
                ))}
              </div>
            )}
          </DutyPanel>
          <aside className="card du-side">
            <div className="od-kicker">飞轮</div>
            <h3>从经验生成建议</h3>
            <p className="lead">只进待确认队列，不会自动改正式规则。</p>
            <button
              type="button"
              className="primary"
              onClick={() =>
                wrap(async () => {
                  const r = await api.promoteFeedback(sceneCode, 1);
                  setMsg(r.note || `已生成 ${r.count || 0} 条建议`);
                  await refreshImprove();
                })
              }
            >
              生成建议
            </button>
          </aside>
        </div>
      )}

      {tab === "topics" && (
        <div className="du-body has-side">
          <DutyPanel className="du-stage">
            {!(workTopics || []).length ? (
              <DutyEmpty title="尚未登记主题">
                <p>登记应覆盖的工作主题；有对应覆盖规则会标成已覆盖。</p>
              </DutyEmpty>
            ) : (
              <div className="du-card-grid">
                {workTopics.map((t) => (
                  <DutyListCard
                    key={t.id}
                    title={t.title}
                    meta={`关联规则 ${(t.linked_rule_ids || []).join(",") || "无"}`}
                    badges={<DutyStatus value={t.status} />}
                  />
                ))}
              </div>
            )}
          </DutyPanel>
          <aside className="card du-side">
            <div className="od-kicker">登记主题</div>
            <h3>工作主题缺口</h3>
            <label>
              主题标题
              <input value={topicTitle} onChange={(e) => setTopicTitle(e.target.value)} />
            </label>
            <button
              type="button"
              className="primary"
              onClick={() =>
                wrap(async () => {
                  await api.createWorkTopic(sceneCode, topicTitle);
                  setTopicTitle("");
                  setMsg("已登记主题");
                  await refreshImprove();
                })
              }
            >
              登记
            </button>
          </aside>
        </div>
      )}
    </DutyPage>
  );
}
