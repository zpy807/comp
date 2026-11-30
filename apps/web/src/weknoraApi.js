/** WeKnora 兼容 /api/v1 客户端（字段/路径对齐原版）。 */
export function makeWeknoraApi(authHeader = "Bearer admin") {
  const headers = () => ({ Authorization: authHeader });

  async function req(url, opts = {}) {
    const r = await fetch(url, {
      ...opts,
      headers: { ...headers(), ...(opts.headers || {}) },
    });
    if (!r.ok) throw new Error(await r.text());
    return r.json();
  }

  return {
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
  };
}
