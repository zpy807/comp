export function makeApi(authHeader) {
  const headers = () => ({ Authorization: authHeader });

  async function req(url, opts = {}) {
    const r = await fetch(url, {
      ...opts,
      headers: { ...headers(), ...(opts.headers || {}) },
    });
    if (!r.ok) {
      const t = await r.text();
      throw new Error(t || r.statusText);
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
    importOrg: (sceneCode, path) =>
      req(`/api/scenes/${encodeURIComponent(sceneCode)}/import-org?path=${encodeURIComponent(path)}`, {
        method: "POST",
      }),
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
  };
}
