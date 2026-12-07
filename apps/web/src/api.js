const SAMPLE_DUTIES_PATH = "docs/samples/army-military-region/ground-truth/all-duties.csv";

export function makeApi(authHeader) {
  const headers = () => ({ Authorization: authHeader });

  async function req(url, opts = {}) {
    const r = await fetch(url, {
      ...opts,
      headers: { ...headers(), ...(opts.headers || {}) },
    });
    if (!r.ok) {
      const t = await r.text();
      let msg = t || r.statusText;
      try {
        const j = JSON.parse(t);
        if (typeof j?.detail === "string") msg = j.detail;
        else if (Array.isArray(j?.detail))
          msg = j.detail.map((d) => d.msg || JSON.stringify(d)).join("；");
        else if (j?.message) msg = j.message;
      } catch {
        /* keep raw text */
      }
      throw new Error(msg);
    }
    const ct = r.headers.get("content-type") || "";
    if (ct.includes("application/json")) return r.json();
    return r.text();
  }

  return {
    me: () => req("/api/auth/me"),
    users: () => req("/api/auth/users"),
    roles: () => req("/api/auth/roles"),
    apiKeys: () => req("/api/auth/api-keys"),
    createKey: (name, scopes) =>
      req("/api/auth/api-keys", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, scopes }),
      }),
    revokeKey: (id) => req(`/api/auth/api-keys/${id}/revoke`, { method: "POST" }),
    bindings: () => req("/api/auth/bindings"),
    bindKb: (kbId, userId, role) =>
      req(`/api/kb/${kbId}/bindings`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_id: userId, role }),
      }),
    audit: (limit = 40, actor = "", action = "") => {
      const q = new URLSearchParams({ limit: String(limit) });
      if (actor) q.set("actor", actor);
      if (action) q.set("action", action);
      return req(`/api/audit/events?${q}`);
    },
    workspaces: () => req("/api/workspaces"),
    listKb: () => req("/api/kb"),
    getKb: (id) => req(`/api/kb/${id}`),
    createKb: (body) =>
      req("/api/kb", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    folders: (kbId) => req(`/api/kb/${kbId}/folders`),
    addFolder: (kbId, name, parent_id = null) =>
      req(`/api/kb/${kbId}/folders`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, parent_id }),
      }),
    docs: (kbId, folderId) =>
      req(`/api/kb/${kbId}/documents${folderId != null ? `?folder_id=${folderId}` : ""}`),
    getDoc: (id) => req(`/api/kb/documents/${id}`),
    chunks: (kbId, documentId) =>
      req(`/api/kb/${kbId}/chunks${documentId ? `?document_id=${documentId}` : ""}`),
    getChunk: (id) => req(`/api/kb/chunks/${id}`),
    chunkDiff: (id, from, to) =>
      req(`/api/kb/chunks/${id}/diff?from_version=${from}&to_version=${to}`),
    editChunk: (id, content, note = "", confirm = false) =>
      req(`/api/kb/chunks/${id}/edit?confirm=${confirm}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content, note }),
      }),
    rollbackChunk: (id, toVersion, confirm = false) =>
      req(`/api/kb/chunks/${id}/rollback?to_version=${toVersion}&confirm=${confirm}`, {
        method: "POST",
      }),
    upload: async (kbId, file, folderId) => {
      const fd = new FormData();
      fd.append("file", file);
      const q = folderId != null ? `?folder_id=${folderId}` : "";
      const r = await fetch(`/api/kb/${kbId}/documents/upload${q}`, {
        method: "POST",
        headers: headers(),
        body: fd,
      });
      if (!r.ok) throw new Error(await r.text());
      return r.json();
    },
    processDoc: (kbId, docId, confirm = false, asyncRun = false) =>
      req(
        `/api/kb/${kbId}/documents/${docId}/process?confirm=${confirm}&async_run=${asyncRun}`,
        { method: "POST" }
      ),
    batchReprocess: (kbId, documentIds) =>
      req(`/api/kb/${kbId}/documents/batch-reprocess`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ document_ids: documentIds }),
      }),
    jobs: (kbId) => req(`/api/ingest/jobs${kbId ? `?kb_id=${kbId}` : ""}`),
    getJob: (id) => req(`/api/ingest/jobs/${id}`),
    runJob: (id) => req(`/api/ingest/jobs/${id}/run`, { method: "POST" }),
    search: (query, kbId) =>
      req("/api/retrieve/search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query, kb_id: kbId, limit: 10 }),
      }),
    ask: (question, kbId, sessionId) =>
      req("/api/rag/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, kb_id: kbId, session_id: sessionId, limit: 5 }),
      }),
    sessions: () => req("/api/rag/sessions"),
    messages: (id) => req(`/api/rag/sessions/${id}/messages`),
    agentChat: (message, kbId, sessionId) =>
      req("/api/agent/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message, kb_id: kbId, session_id: sessionId }),
      }),
    actions: (status = "pending") => req(`/api/agent/actions?status=${status}`),
    confirmAction: (id) => req(`/api/agent/actions/${id}/confirm`, { method: "POST" }),
    rejectAction: (id) => req(`/api/agent/actions/${id}/reject`, { method: "POST" }),
    parsers: () => req("/api/ingest/parsers"),
    tools: () => req("/api/agent/tools"),

    // 职责审核
    nav: () => req("/api/nav"),
    listScenes: () => req("/api/scenes"),
    createScene: (body) =>
      req("/api/scenes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    deleteScene: (sceneCode) =>
      req(`/api/scenes/${encodeURIComponent(sceneCode)}`, { method: "DELETE" }),
    deleteSceneById: (sceneId) =>
      req(`/api/scenes/id/${encodeURIComponent(String(sceneId))}`, { method: "DELETE" }),
    importOrg: (sceneCode, path) =>
      req(`/api/scenes/${encodeURIComponent(sceneCode)}/import-org?path=${encodeURIComponent(path)}`, {
        method: "POST",
      }),
    importOrgFile: async (sceneCode, file) => {
      const fd = new FormData();
      fd.append("file", file);
      const r = await fetch(`/api/scenes/${encodeURIComponent(sceneCode)}/import-org-file`, {
        method: "POST",
        headers: headers(),
        body: fd,
      });
      if (!r.ok) throw new Error(await r.text());
      return r.json();
    },
    importOrgOutline: (sceneCode, text, replace = false) =>
      req(`/api/scenes/${encodeURIComponent(sceneCode)}/org-outline`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, replace }),
      }),
    bootstrapFromPowerListFile: async (
      sceneCode,
      file,
      {
        extractRules = true,
        forceCreateOrg = false,
        inferOrgHierarchy = true,
      } = {}
    ) => {
      const fd = new FormData();
      fd.append("file", file);
      // 权责清单只补组织、抽规则，不进材料库
      fd.append("extract_rules", String(extractRules));
      fd.append("force_create_org", String(forceCreateOrg));
      fd.append("infer_org_hierarchy", String(inferOrgHierarchy));
      const r = await fetch(
        `/api/scenes/${encodeURIComponent(sceneCode)}/bootstrap-from-power-list-file`,
        {
          method: "POST",
          headers: headers(),
          body: fd,
        }
      );
      if (!r.ok) throw new Error(await r.text());
      return r.json();
    },
    bootstrapFromPowerListPath: (sceneCode, body) =>
      req(`/api/scenes/${encodeURIComponent(sceneCode)}/bootstrap-from-power-list`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          infer_org_hierarchy: true,
          ...body,
        }),
      }),
    createOrgNode: (sceneCode, body) =>
      req(`/api/scenes/${encodeURIComponent(sceneCode)}/org-nodes`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    updateOrgNode: (nodeId, body) =>
      req(`/api/org-nodes/${nodeId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    disableOrgNode: (nodeId) => req(`/api/org-nodes/${nodeId}/disable`, { method: "POST" }),
    enableOrgNode: (nodeId) => req(`/api/org-nodes/${nodeId}/enable`, { method: "POST" }),
    deleteOrgNode: (nodeId) => req(`/api/org-nodes/${nodeId}`, { method: "DELETE" }),
    departments: (sceneCode) => req(`/api/scenes/${encodeURIComponent(sceneCode)}/departments`),
    listBatches: (sceneCode) => req(`/api/scenes/${encodeURIComponent(sceneCode)}/batches`),
    createBatch: (sceneCode, name = "联审批次") =>
      req(`/api/scenes/${encodeURIComponent(sceneCode)}/batches?name=${encodeURIComponent(name)}`, {
        method: "POST",
      }),
    getBatch: (id) => req(`/api/batches/${id}`),
    ingestCsv: (batchId, path) =>
      req(`/api/batches/${batchId}/ingest-csv?path=${encodeURIComponent(path)}`, { method: "POST" }),
    ingestPath: (batchId, path, department_hint = "", replace_department = false) =>
      req(`/api/batches/${batchId}/ingest-path`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path, department_hint, replace_department }),
      }),
    ingestFile: async (batchId, file, department_hint = "", replace_department = false) => {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("department_hint", department_hint);
      fd.append("replace_department", String(replace_department));
      const r = await fetch(`/api/batches/${batchId}/ingest-file`, {
        method: "POST",
        headers: headers(),
        body: fd,
      });
      if (!r.ok) throw new Error(await r.text());
      return r.json();
    },
    runBatch: (batchId) => req(`/api/batches/${batchId}/run`, { method: "POST" }),
    pipeline: (batchId) => req(`/api/batches/${batchId}/pipeline`),
    findings: (batchId, category) =>
      req(`/api/batches/${batchId}/findings${category ? `?category=${encodeURIComponent(category)}` : ""}`),
    pendingItems: (batchId) => req(`/api/batches/${batchId}/pending-items`),
    materials: (batchId) => req(`/api/batches/${batchId}/materials`),
    materialDiff: (materialId, fromVersion, toVersion) =>
      req(`/api/materials/${materialId}/diff?from_version=${fromVersion}&to_version=${toVersion}`),
    decide: (findingId, status, note = "") =>
      req(`/api/findings/${findingId}/decision`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status, note }),
      }),
    finalizeBatch: (batchId) => req(`/api/batches/${batchId}/finalize`, { method: "POST" }),
    reportMd: (batchId) => req(`/api/batches/${batchId}/report.md`),
    assignQuery: (batchId, keyword) =>
      req(`/api/batches/${batchId}/assign-query`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ keyword }),
      }),
    frameworkProposals: (sceneCode, status = "pending") =>
      req(
        `/api/scenes/${encodeURIComponent(sceneCode)}/framework/proposals?status=${encodeURIComponent(status || "")}`
      ),
    proposeFrameworkFromBatch: (sceneCode, batchId) =>
      req(
        `/api/scenes/${encodeURIComponent(sceneCode)}/framework/propose-from-batch?batch_id=${batchId}`,
        { method: "POST" }
      ),
    resolveFrameworkProposal: (id, accept, note = "") =>
      req(`/api/framework/proposals/${id}/resolve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ accept, note }),
      }),
    proposeFrameworkFromKb: (sceneCode, kbId = null) =>
      req(
        `/api/scenes/${encodeURIComponent(sceneCode)}/framework/propose-from-kb${kbId != null ? `?kb_id=${kbId}` : ""}`,
        { method: "POST" }
      ),
    patchDutyItem: (id, body) =>
      req(`/api/duty-items/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    confirmDutyItem: (id) => req(`/api/duty-items/${id}/confirm`, { method: "POST" }),
    assignBatch: (batchId, assignee) =>
      req(`/api/batches/${batchId}/assign`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ assignee }),
      }),
    returnBatch: (batchId, note) =>
      req(`/api/batches/${batchId}/return`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ note }),
      }),
    changeImpact: (batchId, matter) =>
      req(`/api/batches/${batchId}/change-impact`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ matter }),
      }),
    materialVersions: (materialId) => req(`/api/materials/${materialId}/versions`),
    plugins: () => req("/api/plugins"),
    evalArmyGold: (framework_mounted = false) =>
      req(`/api/eval/army-gold?framework_mounted=${framework_mounted}`, { method: "POST" }),
    rulePacks: () => req("/api/rules/packs"),
    ruleActive: () => req("/api/rules/packs/active"),
    activateRule: (file) =>
      req("/api/rules/packs/activate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ file }),
      }),
    frameworkSnapshots: (sceneCode) =>
      req(`/api/framework/snapshots?scene_code=${encodeURIComponent(sceneCode)}`),
    frameworkRollback: (snapshot_file) =>
      req("/api/framework/rollback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ snapshot_file }),
      }),
    downloadReportDocx: async (batchId) => {
      const r = await fetch(`/api/batches/${batchId}/report.docx`, { headers: headers() });
      if (!r.ok) throw new Error(await r.text());
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `internal-report-${batchId}.docx`;
      a.click();
      URL.revokeObjectURL(url);
    },

    // 内置分类只读（已取消配置页；增删改接口返回 410）
    listRuleCheckTypes: (enabledOnly = false) =>
      req(`/api/rule-check-types?enabled_only=${enabledOnly}`),
    createRuleCheckType: (body) =>
      req("/api/rule-check-types", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    patchRuleCheckType: (id, body) =>
      req(`/api/rule-check-types/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    deleteRuleCheckType: (id) =>
      req(`/api/rule-check-types/${id}`, { method: "DELETE" }),

    // 正式规则 / 待审草稿 / 飞轮 / 工作主题
    listRules: (sceneCode, enabled = null) =>
      req(
        `/api/scenes/${encodeURIComponent(sceneCode)}/rules${
          enabled == null ? "" : `?enabled=${enabled}`
        }`
      ),
    createRule: (sceneCode, body) =>
      req(`/api/scenes/${encodeURIComponent(sceneCode)}/rules`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    patchRule: (ruleId, body) =>
      req(`/api/rules/${ruleId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    batchEnableRulesByDept: (sceneCode, body) =>
      req(`/api/scenes/${encodeURIComponent(sceneCode)}/rules:batch-enable`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    listRuleSuggestions: (sceneCode, status = "pending", source = "") =>
      req(
        `/api/scenes/${encodeURIComponent(sceneCode)}/rule-suggestions?status=${encodeURIComponent(
          status || ""
        )}${source ? `&source=${encodeURIComponent(source)}` : ""}`
      ),
    proposeRuleSuggestions: (sceneCode, body) =>
      req(`/api/scenes/${encodeURIComponent(sceneCode)}/rule-suggestions:propose`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    createManualRuleSuggestion: (sceneCode, body) =>
      req(`/api/scenes/${encodeURIComponent(sceneCode)}/rule-suggestions`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    deleteRuleSuggestion: (id) =>
      req(`/api/rule-suggestions/${encodeURIComponent(String(id))}`, { method: "DELETE" }),
    extractRulesFromKb: (sceneCode, body = {}) =>
      req(`/api/scenes/${encodeURIComponent(sceneCode)}/rule-suggestions:extract-from-kb`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    decideRuleSuggestion: (id, action, note = "", patch = null) =>
      req(`/api/rule-suggestions/${id}/decide`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(patch ? { action, note, patch } : { action, note }),
      }),
    batchDecideRuleSuggestions: (sceneCode, body) =>
      req(`/api/scenes/${encodeURIComponent(sceneCode)}/rule-suggestions:batch-decide`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    listFeedbackEvents: (sceneCode, learnableOnly = false) =>
      req(
        `/api/scenes/${encodeURIComponent(sceneCode)}/feedback-events?learnable_only=${learnableOnly}`
      ),
    promoteFeedback: (sceneCode, minCount = 1) =>
      req(`/api/scenes/${encodeURIComponent(sceneCode)}/feedback:promote`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ min_count: minCount }),
      }),
    extractRuleDraftFromFeedback: (eventId) =>
      req(`/api/feedback-events/${eventId}/extract-rule-draft`, { method: "POST" }),
    disableFeedback: (eventId) =>
      req(`/api/feedback-events/${eventId}/disable`, { method: "POST" }),
    listWorkTopics: (sceneCode, gapsOnly = false) =>
      req(
        `/api/scenes/${encodeURIComponent(sceneCode)}/work-topics?gaps_only=${gapsOnly}`
      ),
    createWorkTopic: (sceneCode, title, aliases = []) =>
      req(`/api/scenes/${encodeURIComponent(sceneCode)}/work-topics`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, aliases }),
      }),

    // 材料 + 交叉联审（无批次）
    orgTree: (sceneCode) => req(`/api/scenes/${encodeURIComponent(sceneCode)}/org-tree`),
    listMaterials: (sceneCode) =>
      req(`/api/scenes/${encodeURIComponent(sceneCode)}/materials`),
    uploadMaterial: async (sceneCode, orgNodeId, file, replace = true) => {
      const fd = new FormData();
      fd.append("scene_code", sceneCode);
      if (orgNodeId != null && orgNodeId !== "" && Number(orgNodeId) > 0) {
        fd.append("org_node_id", String(orgNodeId));
      }
      fd.append("replace", String(Boolean(replace)));
      fd.append("file", file);
      const r = await fetch("/api/materials", {
        method: "POST",
        headers: headers(),
        body: fd,
      });
      if (!r.ok) {
        const t = await r.text();
        let msg = t || r.statusText;
        try {
          const j = JSON.parse(t);
          if (typeof j?.detail === "string") msg = j.detail;
        } catch {
          /* keep */
        }
        throw new Error(msg);
      }
      return r.json();
    },
    ingestMaterialPath: (sceneCode, orgNodeId, path, replace = false) =>
      req(`/api/scenes/${encodeURIComponent(sceneCode)}/materials:ingest-path`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ org_node_id: orgNodeId, path, replace }),
      }),
    ingestSampleMaterials: (sceneCode, path = SAMPLE_DUTIES_PATH, replace = true) =>
      req(`/api/scenes/${encodeURIComponent(sceneCode)}/materials:ingest-sample`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path, replace }),
      }),
    materialPrecheck: (materialId) => req(`/api/materials/${materialId}/precheck`),
    openMaterialFile: async (materialId) => {
      const r = await fetch(`/api/materials/${materialId}/file`, {
        headers: headers(),
      });
      if (!r.ok) {
        const t = await r.text();
        let msg = t || r.statusText;
        try {
          const j = JSON.parse(t);
          if (typeof j?.detail === "string") msg = j.detail;
        } catch {
          /* keep */
        }
        throw new Error(msg || "打开文件失败");
      }
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const win = window.open(url, "_blank", "noopener,noreferrer");
      if (!win) {
        // 弹窗被拦时退化为触发下载
        const a = document.createElement("a");
        const cd = r.headers.get("content-disposition") || "";
        const m = /filename\*=UTF-8''([^;]+)|filename="?([^";]+)"?/i.exec(cd);
        let name = "material";
        if (m) {
          try {
            name = decodeURIComponent(m[1] || m[2] || name);
          } catch {
            name = m[2] || name;
          }
        }
        a.href = url;
        a.download = name;
        a.rel = "noopener";
        document.body.appendChild(a);
        a.click();
        a.remove();
      }
      // 延迟释放，给新标签页一点加载时间
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
      return { opened: Boolean(win) };
    },
    listReviews: (sceneCode) =>
      req(`/api/scenes/${encodeURIComponent(sceneCode)}/reviews`),
    getReview: (id) => req(`/api/reviews/${id}`),
    createReview: (sceneCode, materialIds, name = "交叉审核") =>
      req("/api/reviews", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ scene_code: sceneCode, material_ids: materialIds, name }),
      }),
    runReview: (reviewId) => req(`/api/reviews/${reviewId}/run`, { method: "POST" }),
    reviewFindings: (reviewId) => req(`/api/reviews/${reviewId}/findings`),
    assignReview: (reviewId, assignee) =>
      req(`/api/reviews/${reviewId}/assign`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ assignee }),
      }),
    returnReview: (reviewId, note) =>
      req(`/api/reviews/${reviewId}/return`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ note }),
      }),
    finalizeReview: (reviewId) =>
      req(`/api/reviews/${reviewId}/finalize`, { method: "POST" }),
    reviewReport: (reviewId) => req(`/api/reviews/${reviewId}/report`),
    verifyReviewReport: (reviewId) =>
      req(`/api/reviews/${reviewId}/report:verify`, { method: "POST" }),
    downloadReviewReport: async (reviewId, format = "docx") => {
      const ext = format === "md" ? "md" : "docx";
      const r = await fetch(`/api/reviews/${reviewId}/report.${ext}`, {
        headers: headers(),
      });
      if (!r.ok) {
        const t = await r.text();
        let msg = t || r.statusText;
        try {
          const j = JSON.parse(t);
          if (typeof j?.detail === "string") msg = j.detail;
        } catch {
          /* keep */
        }
        throw new Error(msg || "下载失败");
      }
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `internal-report-${reviewId}.${ext}`;
      a.click();
      URL.revokeObjectURL(url);
    },
    reviewAssignQuery: (reviewId, keyword) =>
      req(`/api/reviews/${reviewId}/assign-query`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ keyword }),
      }),
  };
}
