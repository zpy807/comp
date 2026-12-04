import React, { useEffect, useMemo, useState } from "react";
import OrgDirectoryPanel from "./OrgDirectoryPanel.jsx";
import {
  AssignPanel,
  ImprovePanel,
  MaterialsPanel,
  ReportsPanel,
  WorkbenchPanel,
} from "./DutyFlowPanels.jsx";
import { DutyStatus } from "./dutyUi.jsx";

const CTX_KEY = "duty-audit-context";
const PAGES = new Set(["scenes", "batches", "workbench", "reports", "assign", "improve"]);
const PAGE_ALIASES = { org: "scenes" };

function normalizePage(raw) {
  const q = PAGE_ALIASES[raw] || raw;
  return q && PAGES.has(q) ? q : null;
}

function readPage(propPage) {
  const fromProp = normalizePage(propPage);
  if (fromProp) return fromProp;
  try {
    const q = new URLSearchParams(window.location.search).get("page");
    const fromQuery = normalizePage(q);
    if (fromQuery) return fromQuery;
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

function flattenOrg(nodes, acc = []) {
  for (const n of nodes || []) {
    acc.push(n);
    if (n.children?.length) flattenOrg(n.children, acc);
  }
  return acc;
}

function ContextBar({
  page,
  scenes,
  sceneCode,
  setSceneCode,
  reviews,
  reviewId,
  setReviewId,
  review,
}) {
  const showReview = page !== "scenes" && page !== "batches" && page !== "improve";
  return (
    <div className="du-context">
      <div className="du-context__main">
        <label className="du-inline-field">
          <span>当前组织</span>
          <select value={sceneCode} onChange={(e) => setSceneCode(e.target.value)}>
            {!scenes.some((s) => s.code === sceneCode) && <option value={sceneCode}>{sceneCode}</option>}
            {scenes.map((s) => (
              <option key={s.code} value={s.code}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
        {showReview && (
          <label className="du-inline-field">
            <span>当前联审</span>
            <select
              value={reviewId || ""}
              onChange={(e) => setReviewId(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">未选择</option>
              {reviews.map((r) => (
                <option key={r.id} value={r.id}>
                  #{r.id} {r.name} · {r.status}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {review && showReview && (
        <div className="du-context__meta">
          <DutyStatus value={review.status} />
          <span>材料 {(review.material_ids || []).length}</span>
          <span>问题 {review.finding_count || 0}</span>
          <span>待人审 {review.pending_human || 0}</span>
          {review.assignee ? <span>分派 {review.assignee}</span> : null}
        </div>
      )}
    </div>
  );
}

export default function DutyAuditPanel({ api, wrap, setMsg, page: pageProp }) {
  const page = useMemo(() => readPage(pageProp), [pageProp]);
  const initial = loadCtx();
  const [scenes, setScenes] = useState([]);
  const [sceneCode, setSceneCodeState] = useState(initial.sceneCode || "army-military-region");
  const [orgTree, setOrgTree] = useState([]);
  const [orgFlat, setOrgFlat] = useState([]);
  const [newSceneName, setNewSceneName] = useState("");
  const [materials, setMaterials] = useState([]);
  const [selectedIds, setSelectedIds] = useState([]);
  const [uploadNodeId, setUploadNodeId] = useState("");
  const [reviews, setReviews] = useState([]);
  const [reviewId, setReviewIdState] = useState(initial.reviewId || null);
  const [review, setReview] = useState(null);
  const [findings, setFindings] = useState([]);
  const [category, setCategory] = useState("");
  const [selected, setSelected] = useState(null);
  const [report, setReport] = useState("");
  const [assignKw, setAssignKw] = useState("年度军事训练");
  const [assignResult, setAssignResult] = useState(null);
  const [severityFilter, setSeverityFilter] = useState("");
  const [decisionNote, setDecisionNote] = useState("");
  const [assignee, setAssignee] = useState("reviewer");
  const [returnNote, setReturnNote] = useState("");
  const [evidenceFocus, setEvidenceFocus] = useState(null);
  const [diffView, setDiffView] = useState(null);
  const [suggestions, setSuggestions] = useState([]);
  const [rules, setRules] = useState([]);
  const [checkTypes, setCheckTypes] = useState([]);
  const [loading, setLoading] = useState(false);

  function setSceneCode(code) {
    setSceneCodeState(code);
    saveCtx({ sceneCode: code });
  }

  function setReviewId(id) {
    setReviewIdState(id);
    saveCtx({ reviewId: id });
  }

  async function refreshScenes() {
    const list = await api.listScenes();
    setScenes(list || []);
    if (list?.length && !list.some((s) => s.code === sceneCode)) {
      setSceneCode(list[0].code);
    }
  }

  async function refreshOrg(code = sceneCode) {
    if (!code) {
      setOrgTree([]);
      setOrgFlat([]);
      return;
    }
    const tree = await api.orgTree(code).catch(() => []);
    const flat = flattenOrg(tree);
    setOrgTree(tree || []);
    setOrgFlat(flat);
    const depts = flat.filter((n) => n.level_type === "department" && n.enabled !== false);
    if (depts.length && !depts.some((d) => String(d.id) === String(uploadNodeId))) {
      setUploadNodeId(String(depts[0].id));
    }
  }

  function genSceneCode(name, existingCodes = []) {
    const ascii = String(name || "")
      .trim()
      .toLowerCase()
      .replace(/[\s　]+/g, "-")
      .replace(/[^a-z0-9_-]+/g, "")
      .replace(/-+/g, "-")
      .replace(/^-|-$/g, "")
      .slice(0, 28);
    const taken = new Set((existingCodes || []).filter(Boolean));
    let base = ascii || `org-${Date.now().toString(36)}`;
    let code = base;
    let n = 2;
    while (taken.has(code)) {
      code = `${base}-${n++}`;
    }
    return code;
  }

  async function ensureScene(code, name) {
    // 无参：沿用当前结构。新建时请显式传入名称（编码可空，由系统生成）。
    let finalCode = code != null ? String(code).trim() : "";
    let finalName = name != null ? String(name).trim() : "";
    if (!finalCode && !finalName) {
      if (sceneCode) {
        finalCode = sceneCode;
        finalName = scenes.find((s) => s.code === sceneCode)?.name || sceneCode;
      } else {
        finalName = "未命名结构";
      }
    }
    if (!finalName) finalName = "未命名结构";
    if (!finalCode) {
      finalCode = genSceneCode(
        finalName,
        (scenes || []).map((s) => s.code).filter(Boolean)
      );
    }
    if (!finalCode) {
      throw new Error("组织编码生成失败，请换个名称再试");
    }
    try {
      await api.createScene({ code: finalCode, name: finalName, framework_mounted: false });
    } catch {
      /* 已存在 */
    }
    setSceneCode(finalCode);
    await refreshScenes();
    return finalCode;
  }

  async function refreshMaterials(code = sceneCode) {
    if (!code) return;
    const list = (await api.listMaterials(code).catch(() => [])) || [];
    setMaterials(list);
    setSelectedIds((prev) => prev.filter((id) => list.some((m) => m.id === id)));
  }

  async function refreshReviews(code = sceneCode) {
    if (!code) return;
    const list = (await api.listReviews(code).catch(() => [])) || [];
    setReviews(list);
    setReviewIdState((prev) => {
      if (prev && list.some((r) => r.id === prev)) {
        saveCtx({ reviewId: prev });
        return prev;
      }
      if (!list.length) return prev;
      const next = list[0].id;
      saveCtx({ reviewId: next });
      return next;
    });
  }

  async function loadReview(id = reviewId) {
    if (!id) {
      setReview(null);
      setFindings([]);
      setReport("");
      return;
    }
    const r = await api.getReview(id);
    setReview(r);
    let fs = await api.reviewFindings(id);
    if (category) fs = fs.filter((f) => f.category === category);
    setFindings(fs);
  }

  async function refreshImprove(code = sceneCode) {
    if (!code) return;
    const [sugs, ruleRows, types] = await Promise.all([
      api.listRuleSuggestions(code, "").catch(() => []),
      api.listRules(code).catch(() => []),
      api.listRuleCheckTypes(false).catch(() => []),
    ]);
    setSuggestions(sugs);
    setRules(ruleRows);
    setCheckTypes(Array.isArray(types) ? types : []);
  }

  useEffect(() => {
    let cancelled = false;
    wrap(async () => {
      setLoading(true);
      try {
        await refreshScenes();
        if (cancelled) return;
        await refreshOrg(sceneCode);
        if (cancelled) return;
        await refreshMaterials(sceneCode);
        if (cancelled) return;
        await refreshReviews(sceneCode);
      } finally {
        if (!cancelled) setLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [sceneCode]);

  useEffect(() => {
    if (page === "scenes" || page === "batches" || page === "improve") return;
    wrap(() => loadReview(reviewId));
  }, [reviewId, category, page]);

  useEffect(() => {
    if (page !== "improve") return;
    wrap(() => refreshImprove(sceneCode));
  }, [page, sceneCode]);

  const deptNodes = orgFlat.filter((n) => n.enabled !== false);
  const canCreateReview = selectedIds.length >= 2;
  const canRun = Boolean(reviewId && review && (review.material_ids || []).length >= 2);

  function toggleMaterial(id) {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  async function createReview() {
    const r = await api.createReview(sceneCode, selectedIds, `联审-${new Date().toLocaleString()}`);
    setReviewId(r.id);
    await refreshReviews();
    setMsg(`已创建联审 #${r.id}，请到「审核工作台」跑审`);
  }

  return (
    <div className="du-shell">
      <ContextBar
        page={page}
        scenes={scenes}
        sceneCode={sceneCode}
        setSceneCode={setSceneCode}
        reviews={reviews}
        reviewId={reviewId}
        setReviewId={setReviewId}
        review={review}
      />
      {loading && <p className="du-loading">正在加载组织与材料…</p>}

      {page === "scenes" && (
        <OrgDirectoryPanel
          api={api}
          wrap={wrap}
          setMsg={setMsg}
          sceneCode={sceneCode}
          setSceneCode={setSceneCode}
          scenes={scenes}
          orgTree={orgTree}
          orgFlat={orgFlat}
          refreshOrg={refreshOrg}
          refreshScenes={refreshScenes}
          ensureScene={ensureScene}
          newSceneName={newSceneName}
          setNewSceneName={setNewSceneName}
        />
      )}

      {page === "batches" && (
        <MaterialsPanel
          api={api}
          wrap={wrap}
          setMsg={setMsg}
          sceneCode={sceneCode}
          deptNodes={deptNodes}
          uploadNodeId={uploadNodeId}
          setUploadNodeId={setUploadNodeId}
          materials={materials}
          selectedIds={selectedIds}
          toggleMaterial={toggleMaterial}
          refreshMaterials={refreshMaterials}
          canCreateReview={canCreateReview}
          createReview={createReview}
          reviews={reviews}
          setReviewId={setReviewId}
          reviewId={reviewId}
          diffView={diffView}
          setDiffView={setDiffView}
        />
      )}

      {page === "workbench" && (
        <WorkbenchPanel
          api={api}
          wrap={wrap}
          setMsg={setMsg}
          reviewId={reviewId}
          review={review}
          canRun={canRun}
          loadReview={loadReview}
          refreshReviews={refreshReviews}
          findings={findings}
          category={category}
          setCategory={setCategory}
          severityFilter={severityFilter}
          setSeverityFilter={setSeverityFilter}
          selected={selected}
          setSelected={setSelected}
          decisionNote={decisionNote}
          setDecisionNote={setDecisionNote}
          assignee={assignee}
          setAssignee={setAssignee}
          returnNote={returnNote}
          setReturnNote={setReturnNote}
          evidenceFocus={evidenceFocus}
          setEvidenceFocus={setEvidenceFocus}
        />
      )}

      {page === "reports" && (
        <ReportsPanel
          api={api}
          wrap={wrap}
          setMsg={setMsg}
          reviewId={reviewId}
          review={review}
          report={report}
          setReport={setReport}
          refreshReviews={refreshReviews}
          loadReview={loadReview}
        />
      )}

      {page === "assign" && (
        <AssignPanel
          api={api}
          wrap={wrap}
          reviewId={reviewId}
          assignKw={assignKw}
          setAssignKw={setAssignKw}
          assignResult={assignResult}
          setAssignResult={setAssignResult}
        />
      )}

      {page === "improve" && (
        <ImprovePanel
          api={api}
          wrap={wrap}
          setMsg={setMsg}
          sceneCode={sceneCode}
          deptNodes={deptNodes}
          rules={rules}
          suggestions={suggestions}
          checkTypes={checkTypes}
          refreshImprove={refreshImprove}
        />
      )}
    </div>
  );
}
