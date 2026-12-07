import React, { useEffect, useMemo, useState } from "react";
import OrgDirectoryPanel from "./OrgDirectoryPanel.jsx";
import {
  ImprovePanel,
  MaterialsPanel,
  ReportsPanel,
} from "./DutyFlowPanels.jsx";
import { DutyStatus, statusLabel } from "./dutyUi.jsx";

const CTX_KEY = "duty-audit-context";
const PAGES = new Set(["scenes", "batches", "workbench", "reports", "assign", "improve"]);
// 工作台 / 难定责已并入「审核」页，旧链接仍可用
const PAGE_ALIASES = { org: "scenes", workbench: "batches", assign: "batches" };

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
            <span>当前审核</span>
            <select
              value={reviewId || ""}
              onChange={(e) => setReviewId(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">未选择</option>
              {reviews.map((r) => (
                <option key={r.id} value={r.id}>
                  #{r.id} {r.name} · {statusLabel(r.status)}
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
        </div>
      )}
    </div>
  );
}

export default function DutyAuditPanel({ api, wrap, setMsg, page: pageProp }) {
  const page = useMemo(() => readPage(pageProp), [pageProp]);
  const initial = loadCtx();
  const [scenes, setScenes] = useState([]);
  // 不默认写死编码：库里没有该结构时会 404「scene not found」
  const [sceneCode, setSceneCodeState] = useState(initial.sceneCode || "");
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
  const [evidenceFocus, setEvidenceFocus] = useState(null);
  const [diffView, setDiffView] = useState(null);
  const [suggestions, setSuggestions] = useState([]);
  const [rules, setRules] = useState([]);
  const [loading, setLoading] = useState(false);

  function setSceneCode(code) {
    setSceneCodeState(code);
    saveCtx({ sceneCode: code });
  }

  function setReviewId(id) {
    setReviewIdState(id);
    saveCtx({ reviewId: id });
  }

  async function refreshScenes(preferred = sceneCode) {
    const list = (await api.listScenes()) || [];
    setScenes(list);
    let code = preferred || "";
    if (!list.length) {
      // 本地还记着已删/不存在的结构时，清掉，避免后续接口一直 404
      if (code) {
        setSceneCodeState("");
        setReviewIdState(null);
        saveCtx({ sceneCode: "", reviewId: null });
      }
      return "";
    }
    if (!list.some((s) => s.code === code)) {
      code = list[0].code;
      setSceneCodeState(code);
      // 旧组织已不在：审核单编号一并丢掉，交给 refreshReviews 按新组织重选
      setReviewIdState(null);
      saveCtx({ sceneCode: code, reviewId: null });
    }
    return code;
  }

  async function refreshOrg(code = sceneCode) {
    if (!code) {
      setOrgTree([]);
      setOrgFlat([]);
      return;
    }
    let tree;
    try {
      tree = await api.orgTree(code);
    } catch (err) {
      const msg = String(err?.message || err || "");
      if (/scene not found|未找到组织结构/i.test(msg)) {
        setOrgTree([]);
        setOrgFlat([]);
        return;
      }
      throw err;
    }
    const flat = flattenOrg(Array.isArray(tree) ? tree : tree?.children || tree?.data || []);
    setOrgTree(Array.isArray(tree) ? tree : flat.length ? [tree] : []);
    setOrgFlat(flat);
    const depts = flat.filter((n) => n.level_type === "department" && n.enabled !== false);
    // 空值表示「全部 / 根」；所选部门若已不在树里则退回全部
    if (
      uploadNodeId &&
      depts.length &&
      !depts.some((d) => String(d.id) === String(uploadNodeId))
    ) {
      setUploadNodeId("");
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
    const list = await api.listMaterials(code);
    // 兼容直接数组或包一层 data 的返回
    const rows = Array.isArray(list) ? list : list?.data || list?.items || [];
    setMaterials(Array.isArray(rows) ? rows : []);
    setSelectedIds((prev) => prev.filter((id) => rows.some((m) => m.id === id)));
  }

  async function refreshReviews(code = sceneCode) {
    if (!code) {
      setReviews([]);
      setReviewIdState(null);
      saveCtx({ reviewId: null });
      setReview(null);
      setFindings([]);
      setSelected(null);
      return null;
    }
    const list = (await api.listReviews(code).catch(() => [])) || [];
    setReviews(list);
    // 审核单必须属于当前组织；切组织 / 删组织后绝不能沿用旧 reviewId
    // 注意：要同步算出 next 并立刻写入 localStorage，不能只靠 setState 回调
    // （否则后面立刻 loadCtx().reviewId 还会读到已删组织的旧编号 → review not found）
    const prev = loadCtx().reviewId;
    let next = null;
    if (prev && list.some((r) => r.id === prev)) {
      next = prev;
    } else if (list.length) {
      next = list[0].id;
    }
    setReviewIdState(next);
    saveCtx({ reviewId: next });
    if (!next) {
      setReview(null);
      setFindings([]);
      setSelected(null);
    }
    return next;
  }

  async function loadReview(id = reviewId) {
    if (!id) {
      setReview(null);
      setFindings([]);
      setReport("");
      return;
    }
    // 直接按编号拉详情；用返回的组织编码校验，避免「列表还没刷完」时误清空结果
    let r;
    try {
      r = await api.getReview(id);
    } catch (err) {
      const msg = String(err?.message || err || "");
      // 组织删掉后审核单一并没了：清掉本地记忆，不要弹「review not found」
      if (/review not found|未找到审核/i.test(msg)) {
        setReview(null);
        setFindings([]);
        setReport("");
        setSelected(null);
        if (loadCtx().reviewId === id) {
          setReviewIdState(null);
          saveCtx({ reviewId: null });
        }
        return;
      }
      throw err;
    }
    if (r?.scene_code && sceneCode && r.scene_code !== sceneCode) {
      setReview(null);
      setFindings([]);
      setReport("");
      return;
    }
    setReview(r);
    // 全量拉回；类型/档位过滤在结果页本地做，避免点页签却不刷新
    const fs = await api.reviewFindings(id).catch(() => []);
    setFindings(Array.isArray(fs) ? fs : []);
  }

  async function refreshImprove(code = sceneCode) {
    if (!code) return;
    const [sugs, ruleRows] = await Promise.all([
      api.listRuleSuggestions(code, "").catch(() => []),
      api.listRules(code).catch(() => []),
    ]);
    setSuggestions(sugs);
    setRules(ruleRows);
  }

  useEffect(() => {
    // 切组织先清空结果，避免短暂露出上一个组织的审核问题
    setReview(null);
    setFindings([]);
    setSelected(null);
    setSelectedIds([]);
    let cancelled = false;
    wrap(async () => {
      setLoading(true);
      try {
        // 先校正有效结构编码，再用返回值拉树，避免 setState 尚未生效时打到旧编码
        const code = await refreshScenes(sceneCode);
        if (cancelled) return;
        await refreshOrg(code);
        if (cancelled) return;
        await refreshMaterials(code);
        if (cancelled) return;
        const nextReviewId = await refreshReviews(code);
        if (cancelled) return;
        // 用 refreshReviews 同步返回的编号，不要再读可能滞后的 localStorage
        if (nextReviewId && code) await loadReview(nextReviewId);
      } finally {
        if (!cancelled) setLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [sceneCode]);

  useEffect(() => {
    // 组织结构管理 / 规则管理不拉审核结果；审核页内嵌「审核结果」也要拉
    if (page === "scenes" || page === "improve") return;
    if (!reviewId) {
      setReview(null);
      setFindings([]);
      return;
    }
    wrap(() => loadReview(reviewId));
  }, [reviewId, page, sceneCode]);

  useEffect(() => {
    if (page !== "improve") return;
    wrap(() => refreshImprove(sceneCode));
  }, [page, sceneCode]);

  // 根节点：下拉「全部」用；部门节点：筛列表 / 上传优先归属
  const rootNode = useMemo(() => {
    return (
      orgFlat.find((n) => n.level_type === "root" && n.enabled !== false) ||
      orgFlat.find((n) => n.parent_id == null && n.enabled !== false) ||
      null
    );
  }, [orgFlat]);
  const deptNodes = useMemo(() => {
    const depts = orgFlat.filter((n) => n.level_type === "department" && n.enabled !== false);
    if (depts.length) return depts;
    return orgFlat.filter((n) => n.enabled !== false && n.id !== rootNode?.id);
  }, [orgFlat, rootNode]);
  // 单份材料也可开审（单部门先查表述问题）；多部门对照再勾多家
  const canCreateReview = selectedIds.length >= 1;
  const canRun = Boolean(reviewId && review && (review.material_ids || []).length >= 1);

  function toggleMaterial(id) {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  async function createReview() {
    const r = await api.createReview(sceneCode, selectedIds, `审核-${new Date().toLocaleString()}`);
    setReviewId(r.id);
    const run = await api.runReview(r.id);
    await refreshReviews();
    await loadReview(r.id);
    setMsg(`审核完成：${run.finding_count ?? 0} 条问题`);
    return r;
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
          rootNode={rootNode}
          uploadNodeId={uploadNodeId}
          setUploadNodeId={setUploadNodeId}
          materials={materials}
          selectedIds={selectedIds}
          toggleMaterial={toggleMaterial}
          refreshMaterials={refreshMaterials}
          refreshOrg={refreshOrg}
          canCreateReview={canCreateReview}
          createReview={createReview}
          reviews={reviews}
          setReviewId={setReviewId}
          setSelectedIds={setSelectedIds}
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
          evidenceFocus={evidenceFocus}
          setEvidenceFocus={setEvidenceFocus}
          diffView={diffView}
          setDiffView={setDiffView}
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

      {page === "improve" && (
        <ImprovePanel
          api={api}
          wrap={wrap}
          setMsg={setMsg}
          sceneCode={sceneCode}
          deptNodes={deptNodes}
          rules={rules}
          suggestions={suggestions}
          refreshImprove={refreshImprove}
          refreshOrg={refreshOrg}
        />
      )}
    </div>
  );
}
