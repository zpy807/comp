import React, { useEffect, useState } from "react";

/**
 * 会话与对话体验联调面板。
 * 完整 UI 在 apps/weknora-web；本面板验证 fork/rewind/steer/附件/历史搜索/记忆等 API。
 */
export default function ChatExperiencePanel({ api, wrap, setMsg }) {
  const [tab, setTab] = useState("session");
  const [sessions, setSessions] = useState([]);
  const [sessionId, setSessionId] = useState("");
  const [messages, setMessages] = useState([]);
  const [query, setQuery] = useState("你好");
  const [steerList, setSteerList] = useState([]);
  const [history, setHistory] = useState(null);
  const [memory, setMemory] = useState([]);
  const [attachments, setAttachments] = useState([]);

  async function refreshSessions() {
    const r = await api.listSessions(1, 20);
    setSessions(r.data || []);
    if (!sessionId && (r.data || [])[0]) setSessionId(r.data[0].id);
  }

  async function refreshMessages(sid = sessionId) {
    if (!sid) return;
    const r = await api.loadMessages(sid, 50);
    setMessages(r.data || []);
  }

  useEffect(() => {
    wrap(async () => {
      if (tab === "session") await refreshSessions();
      if (tab === "history") setHistory(await api.chatHistoryStats());
      if (tab === "memory") setMemory(((await api.listMemoryItems()).data) || []);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab]);

  return (
    <div className="card">
      <h2>会话与对话体验</h2>
      <p className="lead">
        对齐官方文档：分叉/回滚、运行中追加、临时附件、历史搜索、长期记忆。完整聊天页见 weknora-web。
      </p>
      <div className="seg" style={{ marginBottom: 12 }}>
        {[
          ["session", "会话 / 分叉回滚"],
          ["steer", "追加消息"],
          ["attach", "临时附件"],
          ["history", "历史搜索"],
          ["memory", "长期记忆"],
        ].map(([id, label]) => (
          <button key={id} className={tab === id ? "active" : ""} onClick={() => setTab(id)}>
            {label}
          </button>
        ))}
      </div>

      {tab === "session" && (
        <div>
          <div className="actions">
            <button
              className="primary"
              onClick={() =>
                wrap(async () => {
                  const r = await api.createSession({ title: `联调-${Date.now()}` });
                  setSessionId(r.data.id);
                  setMsg(`已创建会话 ${r.data.id}`);
                  await refreshSessions();
                })
              }
            >
              新建会话
            </button>
            <button className="ghost" onClick={() => wrap(refreshSessions)}>
              刷新列表
            </button>
            <select value={sessionId} onChange={(e) => setSessionId(e.target.value)}>
              <option value="">选择会话</option>
              {sessions.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.title} {s.is_fork ? "(分支)" : ""}
                </option>
              ))}
            </select>
            <button className="ghost" onClick={() => wrap(() => refreshMessages())}>
              加载消息
            </button>
          </div>
          <div className="actions">
            <input style={{ flex: 1 }} value={query} onChange={(e) => setQuery(e.target.value)} />
            <button
              className="primary"
              disabled={!sessionId}
              onClick={() =>
                wrap(async () => {
                  // 先落两条消息，方便测 fork/rewind
                  await api.seedChatTurn(sessionId, query, `回答：${query}`);
                  setMsg("已写入一轮问答");
                  await refreshMessages();
                })
              }
            >
              写入一轮问答
            </button>
            <button
              className="ghost"
              disabled={!sessionId || !messages.length}
              onClick={() =>
                wrap(async () => {
                  const mid = messages[0]?.id;
                  const r = await api.forkSession(sessionId, mid);
                  setMsg(`已分叉 → ${r.data.session_id}`);
                  await refreshSessions();
                })
              }
            >
              从首条分叉
            </button>
            <button
              className="danger"
              disabled={!sessionId || messages.length < 2}
              onClick={() =>
                wrap(async () => {
                  const mid = messages[messages.length - 1]?.id;
                  const r = await api.rewindSession(sessionId, mid);
                  setMsg(`已回滚，删除 ${r.data.deleted_message_ids?.length || 0} 条`);
                  await refreshMessages();
                })
              }
            >
              回滚到末条助手前
            </button>
          </div>
          <ul className="plain-list">
            {messages.map((m) => (
              <li key={m.id}>
                <strong>{m.role}</strong> · {(m.content || "").slice(0, 80)}
              </li>
            ))}
          </ul>
        </div>
      )}

      {tab === "steer" && (
        <div>
          <div className="actions">
            <select value={sessionId} onChange={(e) => setSessionId(e.target.value)}>
              {sessions.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.title}
                </option>
              ))}
            </select>
            <button
              className="primary"
              disabled={!sessionId}
              onClick={() =>
                wrap(async () => {
                  // 制造未完成助手消息，再 steer
                  await api.seedIncompleteAssistant(sessionId, "生成中…");
                  const r = await api.steerSession(sessionId, "补充：请更简短", "after");
                  setMsg(`steer status=${r.status || r.data?.status}`);
                  setSteerList(((await api.listSteer(sessionId)).data) || []);
                })
              }
            >
              排队追加
            </button>
            <button
              className="ghost"
              disabled={!sessionId}
              onClick={() => wrap(async () => setSteerList(((await api.listSteer(sessionId)).data) || []))}
            >
              刷新队列
            </button>
          </div>
          <ul className="plain-list">
            {steerList.map((s) => (
              <li key={s.steer_id}>
                {s.delivery} · {s.content}
                <button
                  className="ghost"
                  onClick={() =>
                    wrap(async () => {
                      await api.promoteSteer(sessionId, s.steer_id);
                      setSteerList(((await api.listSteer(sessionId)).data) || []);
                    })
                  }
                >
                  改为立即补充
                </button>
                <button
                  className="danger"
                  onClick={() =>
                    wrap(async () => {
                      await api.removeSteer(sessionId, s.steer_id);
                      setSteerList(((await api.listSteer(sessionId)).data) || []);
                    })
                  }
                >
                  移除
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {tab === "attach" && (
        <div>
          <div className="actions">
            <input
              type="file"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (!f || !sessionId) return;
                wrap(async () => {
                  await api.uploadAttachment(sessionId, f);
                  setMsg(`已上传 ${f.name}`);
                  setAttachments(((await api.listAttachments(sessionId)).data) || []);
                });
              }}
            />
            <button
              className="ghost"
              disabled={!sessionId}
              onClick={() =>
                wrap(async () => setAttachments(((await api.listAttachments(sessionId)).data) || []))
              }
            >
              刷新附件
            </button>
          </div>
          <ul className="plain-list">
            {attachments.map((a) => (
              <li key={a.id}>
                {a.file_name} · {a.status} · {a.file_size}B
              </li>
            ))}
          </ul>
        </div>
      )}

      {tab === "history" && (
        <div>
          <div className="actions">
            <button
              className="primary"
              onClick={() =>
                wrap(async () => {
                  await api.updateChatHistoryConfig({ enabled: true, embedding_model_id: "local-embedding" });
                  setHistory(await api.chatHistoryStats());
                  setMsg("已启用消息索引");
                })
              }
            >
              启用索引
            </button>
            <button
              className="ghost"
              onClick={() =>
                wrap(async () => {
                  const r = await api.searchMessages("你好");
                  setMsg(`搜到 ${(r.data?.items || []).length} 条`);
                })
              }
            >
              搜索「你好」
            </button>
            <button
              className="danger"
              onClick={() =>
                wrap(async () => {
                  setHistory(await api.clearChatHistoryIndex());
                  setMsg("已清空索引");
                })
              }
            >
              清空索引
            </button>
          </div>
          <pre className="preview">{history ? JSON.stringify(history.data || history, null, 2) : "—"}</pre>
        </div>
      )}

      {tab === "memory" && (
        <div>
          <div className="actions">
            <button
              className="primary"
              onClick={() =>
                wrap(async () => {
                  await api.updateMemoryWorkspace({ enabled: true });
                  await api.createMemoryItem({ kind: "preference", content: "回答请简洁" });
                  setMemory(((await api.listMemoryItems()).data) || []);
                })
              }
            >
              启用并新增一条
            </button>
            <button className="ghost" onClick={() => wrap(async () => setMemory(((await api.listMemoryItems()).data) || []))}>
              刷新
            </button>
          </div>
          <ul className="plain-list">
            {memory.map((m) => (
              <li key={m.id}>
                {m.kind} · {m.content}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
