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
  };
}
