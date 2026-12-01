import React, { useEffect, useMemo, useState } from "react";
import { makeApi } from "./api.js";
import DutyAuditPanel from "./DutyAuditPanel.jsx";
import {
  AuditLogPanel,
  EvalPanel,
  OrgPanel,
  PluginsPanel,
  ReportCenterPanel,
  RulesPanel,
} from "./PlatformPanels.jsx";
import ObservabilityPanel from "./ObservabilityPanel.jsx";
import ChatExperiencePanel from "./ChatExperiencePanel.jsx";
import MemoryPanel from "./MemoryPanel.jsx";
import AutomationPanel from "./AutomationPanel.jsx";
import { makeWeknoraApi } from "./weknoraApi.js";

const NAV = [
  { id: "knowledge", label: "知识库" },
  { id: "ingest", label: "解析入库" },
  { id: "org", label: "组织名录" },
  { id: "auditDuty", label: "职责审核" },
  { id: "reportCenter", label: "报告中心" },
  { id: "eval", label: "金标评测" },
  { id: "rules", label: "规则治理" },
  { id: "auditLog", label: "权限审计" },
  { id: "observability", label: "可观测性" },
  { id: "chatExperience", label: "对话体验" },
  { id: "memory", label: "长期记忆" },
  { id: "automation", label: "自动化" },
  { id: "plugins", label: "扩展位" },
  { id: "chat", label: "混合检索" },
  { id: "agent", label: "Agent" },
  { id: "settings", label: "API Key" },
];

function Status({ value }) {
  return <span className={`status ${value || ""}`}>{value || "-"}</span>;
}

export default function App() {
  const [active, setActive] = useState("knowledge");
  const [authHeader, setAuthHeader] = useState("Bearer admin");
  const api = useMemo(() => makeWeknoraApi(authHeader), [authHeader]);
  const dutyApi = useMemo(() => makeApi(authHeader), [authHeader]);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");

  const [kbs, setKbs] = useState([]);
  const [kbId, setKbId] = useState(null);
  const [docs, setDocs] = useState([]);
  const [docId, setDocId] = useState(null);
  const [chunks, setChunks] = useState([]);
  const [chunkDetail, setChunkDetail] = useState(null);
  const [editContent, setEditContent] = useState("");
  const [newKb, setNewKb] = useState({ name: "", type: "document", description: "" });
  const [engines, setEngines] = useState([]);
  const [query, setQuery] = useState("军事训练");
  const [hits, setHits] = useState([]);
  const [actions, setActions] = useState([]);
  const [tools, setTools] = useState([]);
  const [keys, setKeys] = useState([]);
  const [keyReveal, setKeyReveal] = useState("");

  async function wrap(fn) {
    setError("");
    setMsg("");
    try {
      await fn();
    } catch (e) {
      setError(String(e.message || e));
    }
  }

  async function refreshKb() {
    const r = await api.listKb();
    const list = r.data || [];
    setKbs(list);
    const id = kbId && list.some((k) => k.id === kbId) ? kbId : list[0]?.id || null;
    setKbId(id);
    return id;
  }

  async function loadDocs(id = kbId) {
    if (!id) {
      setDocs([]);
      return;
    }
    const r = await api.listKnowledge(id);
    setDocs(r.data || []);
  }

  useEffect(() => {
    wrap(async () => {
      if (active === "knowledge") {
        const id = await refreshKb();
        await loadDocs(id);
      }
      if (active === "ingest") setEngines((await api.listEngines()).data || []);
      if (active === "chat") await refreshKb();
      if (active === "agent") {
        await refreshKb();
        setTools((await api.tools()).data || []);
        setActions((await api.actions("pending")).data || []);
      }
      if (active === "settings") setKeys((await api.listKeys()).data || []);
    });
  }, [active, api]);

  useEffect(() => {
    if (active === "knowledge" && kbId) wrap(() => loadDocs(kbId));
  }, [kbId]);

  return (
    <div className="shell">
      <aside className="side">
        <div className="brand">职责审核平台</div>
        <div className="brand-sub">知识底座 · 职责互核 · 内网</div>
        <nav className="nav">
          {NAV.map((m) => (
            <button key={m.id} className={active === m.id ? "active" : ""} onClick={() => setActive(m.id)}>
              {m.label}
            </button>
          ))}
        </nav>
      </aside>
      <main className="main">
        <div className="topbar">
          <div className="chip">API 前缀 /api/v1</div>
          <label className="chip">
            身份
            <select value={authHeader} onChange={(e) => setAuthHeader(e.target.value)}>
              <option value="Bearer admin">admin</option>
              <option value="Bearer approver">approver</option>
              <option value="Bearer reviewer">reviewer</option>
            </select>
          </label>
        </div>
        {error && <p className="error">{error}</p>}
        {msg && <p className="okmsg">{msg}</p>}

        {active === "knowledge" && (
          <>
            <div className="card" style={{ marginBottom: 14 }}>
              <h2>knowledge-bases</h2>
              <p className="lead">对齐 POST/GET /api/v1/knowledge-bases · type=document|faq|wiki</p>
              <div className="actions">
                <input placeholder="name" value={newKb.name} onChange={(e) => setNewKb({ ...newKb, name: e.target.value })} />
                <select value={newKb.type} onChange={(e) => setNewKb({ ...newKb, type: e.target.value })}>
                  <option value="document">document</option>
                  <option value="faq">faq</option>
                  <option value="wiki">wiki</option>
                </select>
                <button
                  className="primary"
                  onClick={() =>
                    wrap(async () => {
                      await api.createKb(newKb);
                      setNewKb({ name: "", type: "document", description: "" });
                      await refreshKb();
                      setMsg("已创建知识库");
                    })
                  }
                >
                  创建
                </button>
              </div>
              <div className="kb-grid">
                {kbs.map((k) => (
                  <div key={k.id} className={`kb-tile ${kbId === k.id ? "active" : ""}`} onClick={() => setKbId(k.id)}>
                    <div className="type">{k.type}</div>
                    <strong>{k.name}</strong>
                    <div style={{ fontSize: "0.8rem", color: "var(--muted)", marginTop: 8 }}>
                      knowledge={k.knowledge_count} · chunk={k.chunk_count}
                    </div>
                  </div>
                ))}
              </div>
            </div>
            {kbId && (
              <div className="workbench two">
                <div className="card">
                  <h3>knowledge / file</h3>
                  <div className="actions">
                    <input
                      type="file"
                      onChange={(e) => {
                        const f = e.target.files?.[0];
                        if (!f) return;
                        wrap(async () => {
                          const r = await api.upload(kbId, f);
                          setMsg(`上传并解析: ${r.data.parse_status}`);
                          setDocId(r.data.id);
                          await loadDocs(kbId);
                          const ch = await api.chunks(r.data.id);
                          setChunks(ch.data || []);
                        });
                      }}
                    />
                    <button className="ghost" onClick={() => wrap(() => loadDocs(kbId))}>
                      刷新
                    </button>
                  </div>
                  <table>
                    <thead>
                      <tr>
                        <th>title</th>
                        <th>parse_status</th>
                        <th>file_type</th>
                      </tr>
                    </thead>
                    <tbody>
                      {docs.map((d) => (
                        <tr
                          key={d.id}
                          style={{ cursor: "pointer", background: docId === d.id ? "#e5f0eb" : undefined }}
                          onClick={() =>
                            wrap(async () => {
                              setDocId(d.id);
                              setChunks((await api.chunks(d.id)).data || []);
                              setChunkDetail(null);
                            })
                          }
                        >
                          <td>
                            {d.title}
                            <div style={{ fontSize: "0.75rem", color: "var(--muted)" }}>{d.id.slice(0, 8)}…</div>
                          </td>
                          <td>
                            <Status value={d.parse_status} />
                          </td>
                          <td>{d.file_type}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {docId && (
                    <button
                      className="warn"
                      style={{ marginTop: 10 }}
                      onClick={() =>
                        wrap(async () => {
                          const r = await api.reparse(docId);
                          setMsg(`reparse → ${r.data.parse_status}`);
                          await loadDocs(kbId);
                        })
                      }
                    >
                      reparse
                    </button>
                  )}
                </div>
                <div className="card">
                  <h3>chunks</h3>
                  {chunks.map((c) => (
                    <div
                      key={c.id}
                      className="doc-item"
                      onClick={() =>
                        wrap(async () => {
                          const d = await api.getChunk(c.id);
                          setChunkDetail(d.data);
                          setEditContent(d.data.content);
                        })
                      }
                    >
                      <strong>
                        #{c.chunk_index} rev={c.content_revision}
                      </strong>
                      <div style={{ fontSize: "0.85rem" }}>{c.content.slice(0, 160)}</div>
                    </div>
                  ))}
                  {chunkDetail && (
                    <>
                      <textarea value={editContent} onChange={(e) => setEditContent(e.target.value)} />
                      <button
                        className="primary"
                        onClick={() =>
                          wrap(async () => {
                            await api.updateChunk(chunkDetail.knowledge_id, chunkDetail.id, editContent);
                            setMsg("chunk 已更新");
                            setChunks((await api.chunks(chunkDetail.knowledge_id)).data || []);
                          })
                        }
                      >
                        PUT update chunk
                      </button>
                    </>
                  )}
                </div>
              </div>
            )}
          </>
        )}

        {active === "ingest" && (
          <div className="card">
            <h2>parser engines</h2>
            <p className="lead">对齐 GET /api/v1/parser/engines（builtin / markitdown）</p>
            <table>
              <thead>
                <tr>
                  <th>name</th>
                  <th>available</th>
                  <th>file_types</th>
                </tr>
              </thead>
              <tbody>
                {engines.map((e) => (
                  <tr key={e.name}>
                    <td>{e.name}</td>
                    <td>{String(e.available)}</td>
                    <td>
                      <code style={{ fontSize: "0.75rem" }}>{(e.file_types || []).join(", ")}</code>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {active === "chat" && (
          <div className="workbench two">
            <div className="card">
              <h2>hybrid-search</h2>
              <p className="lead">POST /knowledge-bases/{"{id}"}/hybrid-search · query_text / match_count</p>
              <select value={kbId || ""} onChange={(e) => setKbId(e.target.value)}>
                {kbs.map((k) => (
                  <option key={k.id} value={k.id}>
                    {k.name}
                  </option>
                ))}
              </select>
              <div className="actions" style={{ marginTop: 10 }}>
                <input style={{ flex: 1 }} value={query} onChange={(e) => setQuery(e.target.value)} />
                <button
                  className="primary"
                  onClick={() =>
                    wrap(async () => {
                      const r = await api.hybridSearch(kbId, query, 8);
                      setHits(r.data || []);
                    })
                  }
                >
                  检索
                </button>
              </div>
            </div>
            <div className="card">
              <h3>SearchResult</h3>
              {hits.map((h) => (
                <div key={h.id} className="hit-item">
                  <strong>
                    score={h.score} match_type={h.match_type}
                  </strong>
                  <div className="cite">
                    {h.knowledge_title} / {h.knowledge_filename}
                  </div>
                  <div style={{ fontSize: "0.85rem" }}>{h.content?.slice(0, 220)}</div>
                </div>
              ))}
            </div>
          </div>
        )}

        {active === "agent" && (
          <div className="workbench two">
            <div className="card">
              <h2>Agent tools / HITL</h2>
              <p className="lead">写操作走 propose → confirm</p>
              <div className="lead">tools: {(tools || []).map((t) => t.name).join(", ")}</div>
              <button
                className="warn"
                disabled={!docId}
                onClick={() =>
                  wrap(async () => {
                    await api.propose("propose_reparse", { knowledge_id: docId });
                    setActions((await api.actions("pending")).data || []);
                    setMsg("已提出 reparse");
                  })
                }
              >
                propose reparse 当前文档
              </button>
            </div>
            <div className="card">
              <h3>pending actions</h3>
              {actions.map((a) => (
                <div key={a.id} className="doc-item">
                  <strong>
                    {a.action_type} · {a.id.slice(0, 8)}
                  </strong>
                  <div className="actions">
                    <button className="primary" onClick={() => wrap(async () => { await api.confirm(a.id); setActions((await api.actions("pending")).data || []); setMsg("已确认"); })}>
                      confirm
                    </button>
                    <button className="danger" onClick={() => wrap(async () => { await api.reject(a.id); setActions((await api.actions("pending")).data || []); })}>
                      reject
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {active === "org" && <OrgPanel api={dutyApi} wrap={wrap} setMsg={setMsg} />}
        {active === "auditDuty" && <DutyAuditPanel api={dutyApi} wrap={wrap} setMsg={setMsg} />}
        {active === "reportCenter" && <ReportCenterPanel api={dutyApi} wrap={wrap} setMsg={setMsg} />}
        {active === "eval" && <EvalPanel api={dutyApi} wrap={wrap} setMsg={setMsg} />}
        {active === "rules" && <RulesPanel api={dutyApi} wrap={wrap} setMsg={setMsg} />}
        {active === "auditLog" && <AuditLogPanel api={dutyApi} wrap={wrap} />}
        {active === "observability" && (
          <ObservabilityPanel api={api} wrap={wrap} setMsg={setMsg} />
        )}
        {active === "chatExperience" && (
          <ChatExperiencePanel api={api} wrap={wrap} setMsg={setMsg} />
        )}
        {active === "memory" && <MemoryPanel api={api} wrap={wrap} setMsg={setMsg} />}
        {active === "automation" && <AutomationPanel api={api} wrap={wrap} setMsg={setMsg} />}
        {active === "plugins" && <PluginsPanel api={dutyApi} wrap={wrap} />}

        {active === "settings" && (
          <div className="card">
            <h2>tenant-api-keys</h2>
            <p className="lead">capabilities: retrieve / ingest / chat / manage_kbs …</p>
            {keyReveal && <p className="okmsg">新密钥（只显示一次）：{keyReveal}</p>}
            <div className="actions">
              <button
                className="primary"
                onClick={() =>
                  wrap(async () => {
                    const r = await api.createKey({
                      name: `key-${Date.now()}`,
                      capabilities: ["retrieve", "ingest", "chat"],
                    });
                    setKeyReveal(r.data.api_key);
                    setKeys((await api.listKeys()).data || []);
                  })
                }
              >
                创建
              </button>
            </div>
            <table>
              <thead>
                <tr>
                  <th>name</th>
                  <th>api_key</th>
                  <th>capabilities</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {keys.map((k) => (
                  <tr key={k.id}>
                    <td>{k.name}</td>
                    <td>{k.api_key}</td>
                    <td>
                      <code style={{ fontSize: "0.75rem" }}>{(k.capabilities || []).join(",")}</code>
                    </td>
                    <td>
                      {!k.revoked_at && (
                        <button className="ghost" onClick={() => wrap(async () => { await api.revokeKey(k.id); setKeys((await api.listKeys()).data || []); })}>
                          revoke
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </main>
    </div>
  );
}
