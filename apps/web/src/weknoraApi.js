/** WeKnora 兼容 /api/v1 客户端（字段/路径对齐原版）。 */
export function makeWeknoraApi(authHeader = "Bearer admin") {
  const headers = () => {
    const rid =
      typeof crypto !== "undefined" && crypto.randomUUID
        ? crypto.randomUUID().replace(/-/g, "").slice(0, 12)
        : `r${Date.now().toString(36)}`;
    return { Authorization: authHeader, "X-Request-ID": rid };
  };

  async function req(url, opts = {}) {
    const r = await fetch(url, {
      ...opts,
      headers: { ...headers(), ...(opts.headers || {}) },
    });
    if (!r.ok) throw new Error(await r.text());
    const ct = r.headers.get("content-type") || "";
    if (ct.includes("application/json")) return r.json();
    return r.text();
  }

  return {
    health: async () => {
      const h = headers();
      const r = await fetch("/health", { headers: h });
      if (!r.ok) throw new Error(await r.text());
      return { body: await r.json(), requestId: r.headers.get("X-Request-ID") || h["X-Request-ID"] };
    },
    tenantAuditLog: (tenantId, params = {}) => {
      const q = new URLSearchParams();
      Object.entries(params).forEach(([k, v]) => {
        if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
      });
      const qs = q.toString();
      return req(`/api/v1/tenants/${tenantId}/audit-log${qs ? `?${qs}` : ""}`);
    },
    systemAuditLog: (params = {}) => {
      const q = new URLSearchParams();
      Object.entries(params).forEach(([k, v]) => {
        if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
      });
      const qs = q.toString();
      return req(`/api/v1/system/admin/audit-log${qs ? `?${qs}` : ""}`);
    },
    runtimeQueues: () => req("/api/v1/system/admin/runtime/queues"),
    runtimeTasks: (queue, state = "pending") =>
      req(`/api/v1/system/admin/runtime/queues/${encodeURIComponent(queue)}/tasks?state=${encodeURIComponent(state)}`),
    mutateRuntimeTask: (queue, taskId, action) =>
      req(
        `/api/v1/system/admin/runtime/queues/${encodeURIComponent(queue)}/tasks/${encodeURIComponent(taskId)}/actions/${encodeURIComponent(action)}`,
        { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" },
      ),
    purgeArchivedTasks: (queue) =>
      req(`/api/v1/system/admin/runtime/queues/${encodeURIComponent(queue)}/archived`, { method: "DELETE" }),

    listEngines: () => req("/api/v1/parser/engines"),
    listKb: () => req("/api/v1/knowledge-bases"),
    createKb: (body) =>
      req("/api/v1/knowledge-bases", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    getKb: (id) => req(`/api/v1/knowledge-bases/${id}`),
    listKnowledge: (kbId) => req(`/api/v1/knowledge-bases/${kbId}/knowledge`),
    listFolders: (kbId) => req(`/api/v1/knowledge-bases/${kbId}/knowledge/folders`),
    upload: async (kbId, file, folderPath = "") => {
      const fd = new FormData();
      fd.append("file", file);
      const q = folderPath ? `?folder_path=${encodeURIComponent(folderPath)}` : "";
      const r = await fetch(`/api/v1/knowledge-bases/${kbId}/knowledge/file${q}`, {
        method: "POST",
        headers: headers(),
        body: fd,
      });
      if (!r.ok) throw new Error(await r.text());
      return r.json();
    },
    hybridSearch: (kbId, query_text, match_count = 10) =>
      req(`/api/v1/knowledge-bases/${kbId}/hybrid-search`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query_text, match_count }),
      }),
    chunks: (knowledgeId) => req(`/api/v1/chunks/${knowledgeId}`),
    getChunk: (id) => req(`/api/v1/chunks/by-id/${id}`),
    updateChunk: (knowledgeId, chunkId, content) =>
      req(`/api/v1/chunks/${knowledgeId}/${chunkId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content }),
      }),
    revisions: (knowledgeId, chunkId) =>
      req(`/api/v1/chunks/${knowledgeId}/${chunkId}/revisions`),
    reparse: (knowledgeId) =>
      req(`/api/v1/knowledge/${knowledgeId}/reparse`, { method: "POST" }),
    listKeys: () => req("/api/v1/tenant-api-keys"),
    createKey: (body) =>
      req("/api/v1/tenant-api-keys", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    revokeKey: (id) => req(`/api/v1/tenant-api-keys/${id}/revoke`, { method: "POST" }),
    tools: async () => {
      const r = await req("/api/v1/agents/tools");
      const d = r.data || {};
      return { ...r, data: d.tools || d };
    },
    knowledgeSearch: (knowledge_base_id, query_text, match_count = 8) =>
      req("/api/v1/knowledge-search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ knowledge_base_id, query_text, match_count }),
      }),
    knowledgeChat: (knowledge_base_id, query_text) =>
      req("/api/v1/knowledge-chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ knowledge_base_id, query_text }),
      }),

    actions: (status = "pending") => req(`/api/v1/agent/actions?status=${status}`),
    propose: (action_type, payload) =>
      req("/api/v1/agent/actions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action_type, payload }),
      }),
    confirm: (id) => req(`/api/v1/agent/actions/${id}/confirm`, { method: "POST" }),
    reject: (id) => req(`/api/v1/agent/actions/${id}/reject`, { method: "POST" }),

    listSessions: (page = 1, page_size = 50) =>
      req(`/api/v1/sessions?page=${page}&page_size=${page_size}`),
    createSession: (body = {}) =>
      req("/api/v1/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    loadMessages: (sessionId, limit = 50) =>
      req(`/api/v1/sessions/${encodeURIComponent(sessionId)}/messages?limit=${limit}`),
    forkSession: (sessionId, messageId) =>
      req(`/api/v1/sessions/${encodeURIComponent(sessionId)}/fork`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message_id: messageId }),
      }),
    rewindSession: (sessionId, messageId) =>
      req(`/api/v1/sessions/${encodeURIComponent(sessionId)}/rewind`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message_id: messageId }),
      }),
    steerSession: (sessionId, content, mode = "after") =>
      req(`/api/v1/sessions/${encodeURIComponent(sessionId)}/steer`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content, mode }),
      }),
    listSteer: (sessionId) => req(`/api/v1/sessions/${encodeURIComponent(sessionId)}/steer`),
    promoteSteer: (sessionId, steerId) =>
      req(`/api/v1/sessions/${encodeURIComponent(sessionId)}/steer/${encodeURIComponent(steerId)}/inject`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      }),
    removeSteer: (sessionId, steerId) =>
      req(`/api/v1/sessions/${encodeURIComponent(sessionId)}/steer/${encodeURIComponent(steerId)}`, {
        method: "DELETE",
      }),
    uploadAttachment: async (sessionId, file) => {
      const fd = new FormData();
      fd.append("file", file);
      const r = await fetch(`/api/v1/sessions/${encodeURIComponent(sessionId)}/attachments`, {
        method: "POST",
        headers: headers(),
        body: fd,
      });
      if (!r.ok) throw new Error(await r.text());
      return r.json();
    },
    listAttachments: (sessionId) =>
      req(`/api/v1/sessions/${encodeURIComponent(sessionId)}/attachments`),
    chatHistoryStats: () => req("/api/v1/messages/chat-history-stats"),
    updateChatHistoryConfig: (body) =>
      req("/api/v1/tenants/kv/chat-history-config", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    searchMessages: (query) =>
      req("/api/v1/messages/search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query }),
      }),
    clearChatHistoryIndex: () =>
      req("/api/v1/messages/chat-history-index/clear", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      }),
    seedChatTurn: async (sessionId, query, answer) => {
      await req(`/api/v1/sessions/${sessionId}/_test/seed-turn`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query, answer }),
      });
    },
    seedIncompleteAssistant: async (sessionId, content) => {
      await req(`/api/v1/sessions/${sessionId}/_test/seed-incomplete`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content }),
      });
    },

    getMemorySettings: () => req("/api/v1/memory/settings"),
    updateMemoryEnabled: (enabled) =>
      req("/api/v1/memory/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_enabled: enabled }),
      }),
    listMemoryItems: (params = {}) => {
      const q = new URLSearchParams();
      Object.entries(params).forEach(([k, v]) => {
        if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
      });
      const qs = q.toString();
      return req(`/api/v1/memory/items${qs ? `?${qs}` : ""}`);
    },
    createMemoryItem: (body) =>
      req("/api/v1/memory/items", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    confirmMemoryItem: (id) =>
      req(`/api/v1/memory/items/${encodeURIComponent(id)}/confirm`, { method: "POST", body: "{}" }),
    rejectMemoryItem: (id) =>
      req(`/api/v1/memory/items/${encodeURIComponent(id)}/reject`, { method: "POST", body: "{}" }),
    deleteMemoryItem: (id) =>
      req(`/api/v1/memory/items/${encodeURIComponent(id)}`, { method: "DELETE" }),
    clearMemoryItems: () => req("/api/v1/memory/items", { method: "DELETE" }),
    exportMemoryItems: () => req("/api/v1/memory/export"),
    listMemoryTopics: (params = {}) => {
      const q = new URLSearchParams(params);
      const qs = q.toString();
      return req(`/api/v1/memory/topics${qs ? `?${qs}` : ""}`);
    },
    observeMemoryTopics: (topics) =>
      req("/api/v1/memory/observe-topics", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ topics }),
      }),
    promoteMemoryTopic: (id) =>
      req(`/api/v1/memory/topics/${encodeURIComponent(id)}/promote`, { method: "POST", body: "{}" }),
    deleteMemoryTopic: (id) =>
      req(`/api/v1/memory/topics/${encodeURIComponent(id)}`, { method: "DELETE" }),
    listMemoryDocuments: (params = {}) => {
      const q = new URLSearchParams(params);
      const qs = q.toString();
      return req(`/api/v1/memory/documents${qs ? `?${qs}` : ""}`);
    },
    deleteMemoryDocument: (id) =>
      req(`/api/v1/memory/documents/${encodeURIComponent(id)}`, { method: "DELETE" }),
    recallMemory: (body) =>
      req("/api/v1/memory/recall", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    searchMemory: (body) =>
      req("/api/v1/memory/search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    extractMemory: (body) =>
      req("/api/v1/memory/extract", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    consolidateMemory: () =>
      req("/api/v1/memory/consolidate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      }),
    getMemoryWorkspace: () => req("/api/v1/tenants/kv/memory-config"),
    updateMemoryWorkspace: (body) =>
      req("/api/v1/tenants/kv/memory-config", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),

    listAutomations: () => req("/api/v1/automations"),
    createAutomation: (body) =>
      req("/api/v1/automations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    updateAutomation: (id, body) =>
      req(`/api/v1/automations/${encodeURIComponent(id)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    deleteAutomation: (id) =>
      req(`/api/v1/automations/${encodeURIComponent(id)}`, { method: "DELETE" }),
    pauseAutomation: (id) =>
      req(`/api/v1/automations/${encodeURIComponent(id)}/pause`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      }),
    resumeAutomation: (id) =>
      req(`/api/v1/automations/${encodeURIComponent(id)}/resume`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      }),
    runAutomationNow: (id) =>
      req(`/api/v1/automations/${encodeURIComponent(id)}/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      }),
    validateAutomationTrigger: (trigger) =>
      req("/api/v1/automations/validate-trigger", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ trigger }),
      }),
    listAutomationRuns: (id, page = 1, pageSize = 20) =>
      req(`/api/v1/automations/${encodeURIComponent(id)}/runs?page=${page}&page_size=${pageSize}`),
    cancelAutomationRun: (runId) =>
      req(`/api/v1/automation-runs/${encodeURIComponent(runId)}/cancel`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      }),
    answerAutomationPrompt: (promptId, approved) =>
      req(`/api/v1/agent/prompts/${encodeURIComponent(promptId)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ approved }),
      }),
    listNotifications: (limit = 20) => req(`/api/v1/notifications?limit=${limit}`),
    markNotificationsRead: (ids = []) =>
      req("/api/v1/notifications/read", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ids }),
      }),
    clearReadNotifications: () => req("/api/v1/notifications/read", { method: "DELETE" }),
    automationSchedulerTick: () =>
      req("/api/v1/automations/scheduler/tick", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      }),
  };
}
